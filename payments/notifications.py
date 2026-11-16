import logging
from decimal import Decimal
from django.conf import settings
from django.utils import timezone
import requests
from payments.models import Booking, BookingSetting

logger = logging.getLogger(__name__)


def send_booking_slack_notification(booking: Booking) -> bool:
    """
    Sends a formatted Slack notification for a confirmed booking.
    Uses Slack webhook URL configured in BookingSetting or settings.SLACK_WEBHOOK_URL.
    """
    try:
        setting = BookingSetting.get_settings()
    except Exception:
        setting = None

    if setting and not setting.slack_notifications_enabled:
        logger.info("Slack notifications are disabled in BookingSetting.")
        return False

    webhook_url = ""
    if setting and setting.slack_webhook_url:
        webhook_url = setting.slack_webhook_url.strip()
    if not webhook_url:
        webhook_url = getattr(settings, "SLACK_WEBHOOK_URL", "").strip()

    if not webhook_url:
        msg = "SLACK_WEBHOOK_URL is not configured (neither in admin BookingSetting nor in settings/.env)."
        logger.warning(msg)
        booking.slack_notification_error = msg
        booking.save(update_fields=["slack_notification_error"])
        return False

    attempt = booking.payment_attempt
    nights = max((attempt.check_out - attempt.check_in).days, 1)
    amount_inr = f"₹{attempt.amount / 100:,.2f}"

    doc_label = attempt.document_type.title() or "ID Proof"
    origin_label = attempt.document_origin.title()
    doc_text = f"✅ {doc_label} ({origin_label})" if attempt.document_file else "⚠️ Not uploaded"

    payload = {
        "text": f"🎉 New Booking Confirmed: {booking.reference} by {attempt.guest_name} ({amount_inr})",
        "blocks": [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": "🏡 New Booking Confirmed — The Soul Stay",
                    "emoji": True,
                },
            },
            {
                "type": "section",
                "fields": [
                    {
                        "type": "mrkdwn",
                        "text": f"*Booking Reference:*\n`{booking.reference}`",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Amount Paid:*\n*{amount_inr}*",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Guest Name:*\n{attempt.guest_name}",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Contact:*\n{attempt.guest_email}\n{attempt.guest_phone}",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Dates:*\n{attempt.check_in:%d %b %Y} → {attempt.check_out:%d %b %Y} ({nights} {'night' if nights == 1 else 'nights'})",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Guests:*\n{attempt.guests} guest{'s' if attempt.guests != 1 else ''}",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*ID Proof:*\n{doc_text}",
                    },
                    {
                        "type": "mrkdwn",
                        "text": f"*Razorpay Payment ID:*\n`{attempt.razorpay_payment_id or 'N/A'}`",
                    },
                    {
                        "type": "mrkdwn",
                        "text": "*Status:*\n✅ Confirmed",
                    },
                ],
            },
            {
                "type": "context",
                "elements": [
                    {
                        "type": "mrkdwn",
                        "text": f"Booked at: {timezone.localtime(booking.created_at):%d %b %Y, %I:%M %p}",
                    }
                ],
            },
        ],
    }

    try:
        response = requests.post(
            webhook_url,
            json=payload,
            headers={"Content-Type": "application/json"},
            timeout=10,
        )
        if response.status_code == 200:
            booking.slack_notification_sent_at = timezone.now()
            booking.slack_notification_error = ""
            booking.save(
                update_fields=["slack_notification_sent_at", "slack_notification_error"]
            )
            logger.info(
                "Slack notification sent successfully for %s", booking.reference
            )
            return True
        else:
            error_msg = f"Slack webhook returned HTTP {response.status_code}: {response.text[:200]}"
            logger.error(
                "Slack notification failed for %s: %s",
                booking.reference,
                error_msg,
            )
            booking.slack_notification_error = error_msg[:1000]
            booking.save(update_fields=["slack_notification_error"])
            return False
    except Exception as exc:
        error_msg = str(exc)
        logger.exception("Slack notification exception for %s", booking.reference)
        booking.slack_notification_error = error_msg[:1000]
        booking.save(update_fields=["slack_notification_error"])
        return False
