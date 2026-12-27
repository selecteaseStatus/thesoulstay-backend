import hashlib
import hmac
import html
import json
import logging
import os
import uuid
from datetime import date, timedelta

import requests
from django.conf import settings
from django.core import signing
from django.core.files.storage import default_storage
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.validators import validate_email
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpRequest, HttpResponseRedirect, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from django.views.decorators.cache import never_cache

from authentication.views import _authenticated_user

from .models import Booking, BookingNight, BookingSetting, PaymentAttempt
from .property_gallery import GALLERY_FILES, gallery_key
from .notifications import send_booking_slack_notification

logger = logging.getLogger(__name__)
RAZORPAY_ORDERS_URL = "https://api.razorpay.com/v1/orders"
HOLD_MINUTES = 15


def _json_body(request: HttpRequest):
    try:
        return json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None


def _request_payload(request: HttpRequest) -> dict:
    if request.POST:
        return dict(request.POST.items())
    return _json_body(request) or {}


def _configuration_error():
    if not settings.RAZORPAY_KEY_ID or not settings.RAZORPAY_KEY_SECRET:
        return "Razorpay credentials have not been added to the backend .env file."
    if not settings.RAZORPAY_KEY_ID.startswith("rzp_test_") and not settings.RAZORPAY_ALLOW_LIVE:
        return "A live Razorpay key was supplied while live payments are disabled in backend/.env (set RAZORPAY_ALLOW_LIVE=True)."
    return ""


def _booking_fields(payload: dict):
    name = str(payload.get("full_name", "")).strip()[:200]
    email = str(payload.get("email", "")).strip()[:254]
    phone = str(payload.get("phone", "")).strip()[:32]
    origin = str(payload.get("origin", "indian")).strip()[:32].lower()
    doc_type = str(payload.get("document_type", "")).strip()[:32].lower()
    try:
        validate_email(email)
        check_in = date.fromisoformat(str(payload.get("check_in", "")))
        check_out = date.fromisoformat(str(payload.get("check_out", "")))
        guests = int(payload.get("guests", 0))
    except (ValidationError, TypeError, ValueError):
        return None
    if not name or len(phone) < 6 or check_out <= check_in or guests not in (1, 2, 3):
        return None
    return {
        "guest_name": name,
        "guest_email": email,
        "guest_phone": phone,
        "check_in": check_in,
        "check_out": check_out,
        "guests": guests,
        "document_type": doc_type,
        "document_origin": origin,
    }


def _night_dates(check_in: date, check_out: date):
    return [
        check_in + timedelta(days=offset)
        for offset in range((check_out - check_in).days)
    ]


def _release_expired_holds() -> None:
    BookingNight.objects.filter(
        payment_attempt__status=PaymentAttempt.Status.CREATED,
        payment_attempt__expires_at__lt=timezone.now(),
    ).delete()


def _booking_payload(booking: Booking) -> dict:
    attempt = booking.payment_attempt
    doc_url = ""
    if attempt.document_file:
        try:
            doc_url = attempt.document_file.url
        except Exception:
            doc_url = ""
    return {
        "reference": booking.reference,
        "status": booking.status,
        "check_in": attempt.check_in.isoformat(),
        "check_out": attempt.check_out.isoformat(),
        "guests": attempt.guests,
        "guest_name": attempt.guest_name,
        "amount": attempt.amount,
        "currency": attempt.currency,
        "payment_id": attempt.razorpay_payment_id,
        "document_type": attempt.document_type,
        "document_origin": attempt.document_origin,
        "document_url": doc_url,
        "email_confirmation_sent": bool(booking.confirmation_email_sent_at),
        "slack_notification_sent": bool(booking.slack_notification_sent_at),
        "created_at": booking.created_at.isoformat(),
    }


def send_booking_confirmation(booking: Booking) -> bool:
    attempt = booking.payment_attempt
    subject = f"Booking confirmed — {booking.reference} | The Soul Stay"
    amount = f"₹{attempt.amount / 100:.2f}"
    text = (
        f"Hello {attempt.guest_name},\n\n"
        f"Your booking at The Soul Stay is confirmed.\n\n"
        f"Booking reference: {booking.reference}\n"
        f"Check-in: {attempt.check_in:%d %B %Y}\n"
        f"Check-out: {attempt.check_out:%d %B %Y}\n"
        f"Guests: {attempt.guests}\n"
        f"Payment: {amount}\n"
        f"Payment ID: {attempt.razorpay_payment_id}\n\n"
        f"Property Location: Udaipur, Rajasthan (Coordinates: 24.606320, 73.720181)\n"
        f"Google Maps: https://www.google.com/maps/search/?api=1&query=24.606320,73.720181\n"
        f"Contact Phone / WhatsApp: +91 96366 27677\n"
        f"Contact Email: tech@selectease.in\n\n"
        "We look forward to welcoming you to Udaipur.\n\nThe Soul Stay"
    )
    safe_name = html.escape(attempt.guest_name)
    is_live = bool(settings.RAZORPAY_ALLOW_LIVE and not settings.RAZORPAY_KEY_ID.startswith("rzp_test_"))
    payment_status_text = "Your booking and payment have been confirmed." if is_live else "Your booking and test payment have been confirmed."
    html_body = f"""
    <div style="font-family:Arial,sans-serif;max-width:620px;margin:auto;color:#34422f">
      <div style="background:#e7ecdc;padding:32px;text-align:center">
        <p style="text-transform:uppercase;letter-spacing:3px;font-size:12px">The Soul Stay · Udaipur</p>
        <h1 style="font-family:Georgia,serif;font-weight:400">Your stay is confirmed</h1>
      </div>
      <div style="padding:32px;border:1px solid #d9ddcf">
        <p>Hello {safe_name},</p>
        <p>Thank you. {payment_status_text}</p>
        <table style="width:100%;border-collapse:collapse;margin:24px 0">
          <tr><td style="padding:10px;border-bottom:1px solid #e5e5df">Booking reference</td><td style="padding:10px;border-bottom:1px solid #e5e5df;text-align:right"><strong>{booking.reference}</strong></td></tr>
          <tr><td style="padding:10px;border-bottom:1px solid #e5e5df">Check-in</td><td style="padding:10px;border-bottom:1px solid #e5e5df;text-align:right">{attempt.check_in:%d %B %Y}</td></tr>
          <tr><td style="padding:10px;border-bottom:1px solid #e5e5df">Check-out</td><td style="padding:10px;border-bottom:1px solid #e5e5df;text-align:right">{attempt.check_out:%d %B %Y}</td></tr>
          <tr><td style="padding:10px;border-bottom:1px solid #e5e5df">Guests</td><td style="padding:10px;border-bottom:1px solid #e5e5df;text-align:right">{attempt.guests}</td></tr>
          <tr><td style="padding:10px;border-bottom:1px solid #e5e5df">Payment</td><td style="padding:10px;border-bottom:1px solid #e5e5df;text-align:right">{amount}</td></tr>
          <tr><td style="padding:10px;border-bottom:1px solid #e5e5df">Location Coordinates</td><td style="padding:10px;border-bottom:1px solid #e5e5df;text-align:right"><a href="https://www.google.com/maps/search/?api=1&query=24.606320,73.720181" style="color:#34422f;font-weight:bold" target="_blank">24.606320, 73.720181 (Open in Maps)</a></td></tr>
          <tr><td style="padding:10px;border-bottom:1px solid #e5e5df">Contact Phone</td><td style="padding:10px;border-bottom:1px solid #e5e5df;text-align:right"><a href="tel:+919636627677" style="color:#34422f">+91 96366 27677</a></td></tr>
          <tr><td style="padding:10px">Support Email</td><td style="padding:10px;text-align:right"><a href="mailto:tech@selectease.in" style="color:#34422f">tech@selectease.in</a></td></tr>
        </table>
        <p>We look forward to welcoming you.</p>
      </div>
    </div>
    """
    try:
        message = EmailMultiAlternatives(
            subject=subject,
            body=text,
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[attempt.guest_email],
        )
        message.attach_alternative(html_body, "text/html")
        if settings.ZEPTOMAIL_API_TOKEN:
            from .email_delivery import send_zeptomail

            send_zeptomail(message, html_body)
        else:
            message.send(fail_silently=False)
        if not settings.ZEPTOMAIL_API_TOKEN and settings.EMAIL_BACKEND.endswith("console.EmailBackend"):
            booking.confirmation_email_error = (
                "Email preview generated in the Django console; SMTP is not configured."
            )
            booking.save(update_fields=["confirmation_email_error"])
            return False
        booking.confirmation_email_sent_at = timezone.now()
        booking.confirmation_email_error = ""
        booking.save(
            update_fields=["confirmation_email_sent_at", "confirmation_email_error"]
        )
        return True
    except Exception as error:
        logger.exception("Booking confirmation email failed for %s", booking.reference)
        booking.confirmation_email_error = str(error)[:1000]
        booking.save(update_fields=["confirmation_email_error"])
        return False


_send_booking_confirmation = send_booking_confirmation


@never_cache
@require_GET
def property_photo(request: HttpRequest, slug: str):
    if slug not in GALLERY_FILES:
        return JsonResponse({"detail": "Photo not found."}, status=404)
    if not settings.AWS_STORAGE_BUCKET_NAME or not hasattr(default_storage, "bucket"):
        return JsonResponse({"detail": "Gallery storage is not configured."}, status=503)
    return HttpResponseRedirect(default_storage.url(gallery_key(slug)))


@never_cache
@require_GET
def availability(request: HttpRequest):
    _release_expired_holds()
    blocked_dates = BookingNight.objects.filter(
        Q(date_block__isnull=False)
        | Q(payment_attempt__status=PaymentAttempt.Status.PAID)
        | Q(
            payment_attempt__status=PaymentAttempt.Status.CREATED,
            payment_attempt__expires_at__gt=timezone.now(),
        ),
        date__gte=timezone.localdate(),
    ).order_by("date").values_list("date", flat=True)
    setting = BookingSetting.get_settings()
    is_live = bool(settings.RAZORPAY_ALLOW_LIVE and not settings.RAZORPAY_KEY_ID.startswith("rzp_test_"))
    return JsonResponse(
        {
            "blocked_dates": [value.isoformat() for value in blocked_dates],
            "pricing": {
                "base_price": float(setting.base_price),
                "is_per_night": setting.is_per_night,
                "currency": setting.currency,
            },
            "is_live": is_live,
        }
    )


@require_GET
def my_bookings(request: HttpRequest):
    user = _authenticated_user(request)
    if user is None:
        return JsonResponse({"detail": "Authentication required."}, status=401)
    bookings = Booking.objects.filter(user=user).select_related("payment_attempt").order_by("-created_at")
    return JsonResponse({"bookings": [_booking_payload(booking) for booking in bookings]})


@csrf_exempt
@require_POST
def create_order(request: HttpRequest):
    configuration_error = _configuration_error()
    if configuration_error:
        return JsonResponse({"detail": configuration_error}, status=503)

    payload = _request_payload(request)
    booking = _booking_fields(payload) if isinstance(payload, dict) else None
    if booking is None:
        return JsonResponse({"detail": "Valid booking and guest details are required."}, status=400)

    document_file = request.FILES.get("document_file")
    if document_file:
        ext = os.path.splitext(document_file.name)[1].lower()
        if ext not in (".jpg", ".jpeg", ".png", ".pdf", ".webp"):
            return JsonResponse({"detail": "Please upload a valid document format (JPG, PNG, or PDF)."}, status=400)
        if document_file.size > 10 * 1024 * 1024:
            return JsonResponse({"detail": "The document file size must be smaller than 10 MB."}, status=400)

    setting = BookingSetting.get_settings()
    nights = max((booking["check_out"] - booking["check_in"]).days, 1)
    if setting.is_per_night:
        total_inr = setting.base_price * nights
    else:
        total_inr = setting.base_price

    amount = int(round(total_inr * 100))
    if amount < 100:
        return JsonResponse(
            {"detail": "The configured booking amount must be at least INR 1.00."},
            status=503,
        )

    receipt = f"soulstay_{uuid.uuid4().hex[:20]}"
    order_payload = {
        "amount": amount,
        "currency": "INR",
        "receipt": receipt,
        "notes": {
            "guest": booking["guest_name"],
            "check_in": booking["check_in"].isoformat(),
            "check_out": booking["check_out"].isoformat(),
        },
    }
    try:
        razorpay_response = requests.post(
            RAZORPAY_ORDERS_URL,
            auth=(settings.RAZORPAY_KEY_ID, settings.RAZORPAY_KEY_SECRET),
            json=order_payload,
            timeout=15,
        )
        razorpay_response.raise_for_status()
        order = razorpay_response.json()
        order_id = order["id"]
    except (requests.RequestException, ValueError, KeyError, TypeError):
        logger.exception("Razorpay order creation failed")
        return JsonResponse(
            {"detail": "Razorpay could not create the test order. Check the test credentials and try again."},
            status=502,
        )

    try:
        with transaction.atomic():
            _release_expired_holds()
            attempt = PaymentAttempt.objects.create(
                user=_authenticated_user(request),
                razorpay_order_id=order_id,
                receipt=receipt,
                amount=amount,
                currency="INR",
                expires_at=timezone.now() + timedelta(minutes=HOLD_MINUTES),
                document_file=document_file,
                **booking,
            )
            BookingNight.objects.bulk_create(
                [
                    BookingNight(payment_attempt=attempt, date=night)
                    for night in _night_dates(booking["check_in"], booking["check_out"])
                ]
            )
    except IntegrityError:
        return JsonResponse(
            {"detail": "One or more selected dates were just booked. Please choose different dates."},
            status=409,
        )
    is_live = bool(settings.RAZORPAY_ALLOW_LIVE and not settings.RAZORPAY_KEY_ID.startswith("rzp_test_"))
    return JsonResponse(
        {
            "key_id": settings.RAZORPAY_KEY_ID,
            "order_id": order_id,
            "hold_token": signing.dumps(order_id, salt="payment-hold"),
            "amount": amount,
            "currency": "INR",
            "name": "The Soul Stay",
            "description": "Booking reservation payment" if is_live else "Test booking payment",
            "is_live": is_live,
            "prefill": {
                "name": booking["guest_name"],
                "email": booking["guest_email"],
                "contact": booking["guest_phone"],
            },
        },
        status=201,
    )


@csrf_exempt
@require_POST
def release_hold(request: HttpRequest):
    payload = _json_body(request)
    try:
        order_id = signing.loads(payload.get("hold_token", ""), salt="payment-hold", max_age=3600)
    except (signing.BadSignature, AttributeError, TypeError):
        return JsonResponse({"detail": "Invalid hold token."}, status=400)
    with transaction.atomic():
        attempt = PaymentAttempt.objects.select_for_update().filter(razorpay_order_id=order_id).first()
        if attempt and attempt.status == PaymentAttempt.Status.CREATED:
            attempt.status = PaymentAttempt.Status.FAILED
            attempt.save(update_fields=["status"])
            attempt.reserved_nights.all().delete()
    return JsonResponse({"ok": True})


@csrf_exempt
@require_POST
def verify_payment(request: HttpRequest):
    configuration_error = _configuration_error()
    if configuration_error:
        return JsonResponse({"detail": configuration_error}, status=503)

    payload = _json_body(request)
    if not isinstance(payload, dict):
        return JsonResponse({"detail": "Invalid payment response."}, status=400)
    order_id = str(payload.get("razorpay_order_id", "")).strip()
    payment_id = str(payload.get("razorpay_payment_id", "")).strip()
    signature = str(payload.get("razorpay_signature", "")).strip()
    if not order_id or not payment_id or not signature:
        return JsonResponse({"detail": "The payment response is incomplete."}, status=400)

    attempt = PaymentAttempt.objects.filter(razorpay_order_id=order_id).first()
    if attempt is None:
        return JsonResponse({"detail": "Payment order was not found."}, status=404)

    expected_signature = hmac.new(
        settings.RAZORPAY_KEY_SECRET.encode("utf-8"),
        f"{order_id}|{payment_id}".encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(expected_signature, signature):
        return JsonResponse({"detail": "Payment signature verification failed."}, status=400)

    with transaction.atomic():
        attempt = PaymentAttempt.objects.select_for_update().get(pk=attempt.pk)
        try:
            booking = attempt.booking
        except Booking.DoesNotExist:
            expected_nights = _night_dates(attempt.check_in, attempt.check_out)
            existing_nights = set(attempt.reserved_nights.values_list("date", flat=True))
            missing_nights = [night for night in expected_nights if night not in existing_nights]
            try:
                BookingNight.objects.bulk_create(
                    [BookingNight(payment_attempt=attempt, date=night) for night in missing_nights]
                )
            except IntegrityError:
                return JsonResponse(
                    {"detail": "Payment was received, but the dates need manual review. Please contact The Soul Stay with your payment ID."},
                    status=409,
                )
            attempt.razorpay_payment_id = payment_id
            attempt.status = PaymentAttempt.Status.PAID
            attempt.paid_at = timezone.now()
            attempt.expires_at = None
            attempt.save(
                update_fields=["razorpay_payment_id", "status", "paid_at", "expires_at"]
            )
            booking = Booking.objects.create(
                reference=f"TSS-{timezone.localdate():%y%m%d}-{uuid.uuid4().hex[:6].upper()}",
                payment_attempt=attempt,
                user=attempt.user,
            )
    email_sent = _send_booking_confirmation(booking) if not booking.confirmation_email_sent_at else True
    slack_sent = send_booking_slack_notification(booking) if not booking.slack_notification_sent_at else True
    return JsonResponse(
        {
            "ok": True,
            "order_id": order_id,
            "payment_id": payment_id,
            "amount": attempt.amount,
            "currency": attempt.currency,
            "booking": _booking_payload(booking),
            "email_sent": email_sent,
            "slack_sent": slack_sent,
        }
    )
