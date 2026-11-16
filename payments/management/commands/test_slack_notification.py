import requests
from django.conf import settings
from django.core.management.base import BaseCommand
from payments.models import BookingSetting


class Command(BaseCommand):
    help = "Send a test notification to the configured Slack webhook URL."

    def add_arguments(self, parser):
        parser.add_argument(
            "--url",
            type=str,
            help="Optional Slack webhook URL to test. Defaults to BookingSetting or SLACK_WEBHOOK_URL from .env.",
        )

    def handle(self, *args, **options):
        url = options.get("url")
        if not url:
            try:
                setting = BookingSetting.get_settings()
                url = setting.slack_webhook_url
            except Exception:
                url = None
        if not url:
            url = getattr(settings, "SLACK_WEBHOOK_URL", "")

        if not url:
            self.stderr.write(
                self.style.ERROR(
                    "No Slack webhook URL found. Set SLACK_WEBHOOK_URL in backend/.env or configure it in Django admin (Booking & Pricing Settings)."
                )
            )
            return

        self.stdout.write(f"Sending test notification to Slack...")
        payload = {
            "text": "🧪 The Soul Stay — Slack notification test",
            "blocks": [
                {
                    "type": "header",
                    "text": {
                        "type": "plain_text",
                        "text": "🏡 The Soul Stay — Test Notification",
                        "emoji": True,
                    },
                },
                {
                    "type": "section",
                    "text": {
                        "type": "mrkdwn",
                        "text": "🎉 *Slack webhook integration is working successfully!*\n\nYou will receive an alert like this whenever a guest completes a booking.",
                    },
                },
                {
                    "type": "section",
                    "fields": [
                        {"type": "mrkdwn", "text": "*Sample Reference:*\n`TSS-TEST-001`"},
                        {"type": "mrkdwn", "text": "*Sample Guest:*\nTest Guest"},
                        {"type": "mrkdwn", "text": "*Sample Amount:*\n₹3,500.00"},
                        {"type": "mrkdwn", "text": "*Status:*\n✅ Integration Active"},
                    ],
                },
            ],
        }

        try:
            resp = requests.post(url, json=payload, headers={"Content-Type": "application/json"}, timeout=10)
            if resp.status_code == 200:
                self.stdout.write(self.style.SUCCESS("✓ Slack notification test sent successfully! Check your Slack channel."))
            else:
                self.stderr.write(
                    self.style.ERROR(
                        f"✗ Slack webhook returned status code {resp.status_code}: {resp.text}"
                    )
                )
        except Exception as exc:
            self.stderr.write(self.style.ERROR(f"✗ Failed to connect to Slack: {exc}"))
