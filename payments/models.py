import os
import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils import timezone


class BookingSetting(models.Model):
    base_price = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("1000.00"),
        help_text="Base price in INR that the customer pays.",
    )
    is_per_night = models.BooleanField(
        default=True,
        help_text="If checked, total amount = Base Price × Nights. If unchecked, Base Price is charged as a flat amount per booking.",
    )
    currency = models.CharField(max_length=3, default="INR")
    slack_webhook_url = models.URLField(
        blank=True,
        default="",
        help_text="Optional Slack Incoming Webhook URL. If empty, falls back to SLACK_WEBHOOK_URL from .env.",
    )
    slack_notifications_enabled = models.BooleanField(
        default=True,
        help_text="Enable or disable Slack notifications when a new booking is confirmed.",
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Booking & Pricing Setting"
        verbose_name_plural = "Booking & Pricing Settings"

    def __str__(self) -> str:
        rate_type = "per night" if self.is_per_night else "flat per booking"
        return f"Pricing: ₹{self.base_price:.2f} ({rate_type})"

    @classmethod
    def get_settings(cls) -> "BookingSetting":
        default_price = Decimal("1000.00")
        env_amount = getattr(settings, "RAZORPAY_BOOKING_AMOUNT_PAISE", None)
        if env_amount:
            try:
                default_price = Decimal(str(env_amount / 100))
            except Exception:
                pass
        setting, _ = cls.objects.get_or_create(
            id=1,
            defaults={
                "base_price": default_price,
                "is_per_night": False if default_price <= 1 else True,
            },
        )
        return setting


def guest_document_upload_path(instance: "PaymentAttempt", filename: str) -> str:
    ext = os.path.splitext(filename)[1].lower()
    clean_receipt = instance.receipt or uuid.uuid4().hex[:12]
    timestamp = timezone.now().strftime("%Y%m%d_%H%M%S")
    return f"guest_documents/{timezone.now():%Y/%m}/{clean_receipt}_{timestamp}{ext}"


class PaymentAttempt(models.Model):
    class Status(models.TextChoices):
        CREATED = "created", "Created"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="payment_attempts",
    )
    razorpay_order_id = models.CharField(max_length=64, unique=True)
    razorpay_payment_id = models.CharField(max_length=64, blank=True)
    receipt = models.CharField(max_length=40, unique=True)
    amount = models.PositiveIntegerField()
    currency = models.CharField(max_length=3, default="INR")
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.CREATED,
    )
    guest_name = models.CharField(max_length=200)
    guest_email = models.EmailField()
    guest_phone = models.CharField(max_length=32)
    check_in = models.DateField()
    check_out = models.DateField()
    guests = models.PositiveSmallIntegerField()
    document_file = models.FileField(
        upload_to=guest_document_upload_path,
        blank=True,
        null=True,
        help_text="Uploaded customer ID proof (Aadhaar, Passport, or Driving Licence)",
    )
    document_type = models.CharField(
        max_length=32,
        blank=True,
        default="",
        help_text="aadhaar, passport, or licence",
    )
    document_origin = models.CharField(
        max_length=32,
        blank=True,
        default="indian",
        help_text="indian or foreign",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return f"{self.razorpay_order_id} ({self.status})"


class Booking(models.Model):
    class Status(models.TextChoices):
        CONFIRMED = "confirmed", "Confirmed"
        CANCELLED = "cancelled", "Cancelled"

    reference = models.CharField(max_length=32, unique=True)
    payment_attempt = models.OneToOneField(
        PaymentAttempt,
        on_delete=models.PROTECT,
        related_name="booking",
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="bookings",
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.CONFIRMED,
    )
    confirmation_email_sent_at = models.DateTimeField(null=True, blank=True)
    confirmation_email_error = models.TextField(blank=True)
    slack_notification_sent_at = models.DateTimeField(null=True, blank=True)
    slack_notification_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return self.reference


class DateBlock(models.Model):
    start_date = models.DateField(help_text="First night to block.")
    end_date = models.DateField(help_text="Last night to block, inclusive.")
    reason = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-start_date"]
        verbose_name_plural = "Date blocks"

    def __str__(self):
        return f"{self.start_date} – {self.end_date}"


class BookingNight(models.Model):
    payment_attempt = models.ForeignKey(
        PaymentAttempt,
        on_delete=models.CASCADE,
        related_name="reserved_nights",
        null=True,
        blank=True,
    )
    date_block = models.ForeignKey(
        DateBlock, on_delete=models.CASCADE, related_name="nights", null=True, blank=True,
    )
    date = models.DateField(unique=True)

    class Meta:
        ordering = ["date"]
        constraints = [models.CheckConstraint(
            condition=(models.Q(payment_attempt__isnull=False, date_block__isnull=True)
                       | models.Q(payment_attempt__isnull=True, date_block__isnull=False)),
            name="booking_night_has_one_owner",
        )]

    def __str__(self) -> str:
        return self.date.isoformat()
