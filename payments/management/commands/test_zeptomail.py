import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.mail import EmailMultiAlternatives
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from payments.email_delivery import send_zeptomail


class Command(BaseCommand):
    help = "Send a sample booking confirmation through ZeptoMail's HTTPS API."

    def add_arguments(self, parser):
        parser.add_argument("recipient", help="Email address to receive the test message.")

    def handle(self, *args, **options):
        recipient = options["recipient"]
        try:
            validate_email(recipient)
        except ValidationError as error:
            raise CommandError("Enter a valid recipient email address.") from error
        if not settings.ZEPTOMAIL_API_TOKEN:
            raise CommandError("Set ZEPTOMAIL_API_TOKEN in the backend environment first.")

        message = EmailMultiAlternatives(
            subject="Test booking confirmation | The Soul Stay",
            body="Hello Test Guest,\n\nThis is a test booking confirmation.\nReference: TSS-TEST\n\nThe Soul Stay",
            from_email=settings.DEFAULT_FROM_EMAIL,
            to=[recipient],
        )
        html_body = (
            '<div style="font-family:Arial,sans-serif;color:#34422f">'
            '<h1>The Soul Stay</h1><p>Hello Test Guest,</p>'
            '<p>This is a test booking confirmation.</p><p>Reference: <strong>TSS-TEST</strong></p></div>'
        )
        try:
            send_zeptomail(message, html_body)
        except (requests.RequestException, RuntimeError, ValueError) as error:
            raise CommandError(f"ZeptoMail test failed: {error}") from error
        self.stdout.write(self.style.SUCCESS("ZeptoMail accepted the test email. Check your inbox and delivery logs."))
