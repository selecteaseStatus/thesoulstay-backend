from decimal import Decimal
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0002_booking_bookingnight_paymentattempt_expires_at"),
    ]

    operations = [
        migrations.CreateModel(
            name="BookingSetting",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                (
                    "base_price",
                    models.DecimalField(
                        decimal_places=2,
                        default=Decimal("1000.00"),
                        help_text="Base price in INR that the customer pays.",
                        max_digits=10,
                    ),
                ),
                (
                    "is_per_night",
                    models.BooleanField(
                        default=True,
                        help_text="If checked, total amount = Base Price × Nights. If unchecked, Base Price is charged as a flat amount per booking.",
                    ),
                ),
                ("currency", models.CharField(default="INR", max_length=3)),
                (
                    "slack_webhook_url",
                    models.URLField(
                        blank=True,
                        default="",
                        help_text="Optional Slack Incoming Webhook URL. If empty, falls back to SLACK_WEBHOOK_URL from .env.",
                    ),
                ),
                (
                    "slack_notifications_enabled",
                    models.BooleanField(
                        default=True,
                        help_text="Enable or disable Slack notifications when a new booking is confirmed.",
                    ),
                ),
                ("updated_at", models.DateTimeField(auto_now=True)),
            ],
            options={
                "verbose_name": "Booking & Pricing Setting",
                "verbose_name_plural": "Booking & Pricing Settings",
            },
        ),
        migrations.AddField(
            model_name="booking",
            name="slack_notification_sent_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="booking",
            name="slack_notification_error",
            field=models.TextField(blank=True),
        ),
    ]
