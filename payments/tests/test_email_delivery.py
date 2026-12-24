from unittest.mock import patch
from io import StringIO

from django.core.mail import EmailMultiAlternatives
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from payments.email_delivery import send_zeptomail


@override_settings(
    ZEPTOMAIL_API_TOKEN="test-token",
    ZEPTOMAIL_API_URL="https://api.zeptomail.in/v1.1/email",
)
class ZeptoMailTests(SimpleTestCase):
    def setUp(self):
        self.message = EmailMultiAlternatives(
            subject="Booking confirmed",
            body="Your booking is confirmed.",
            from_email="The Soul Stay <tech@selectease.in>",
            to=["guest@example.com"],
        )

    @patch("payments.email_delivery.requests.post")
    def test_sends_message_over_https(self, post):
        post.return_value.status_code = 200
        send_zeptomail(self.message, "<p>Confirmed</p>")
        args, kwargs = post.call_args
        self.assertEqual(args[0], "https://api.zeptomail.in/v1.1/email")
        self.assertEqual(kwargs["headers"]["Authorization"], "Zoho-enczapikey test-token")
        self.assertEqual(kwargs["json"]["from"]["address"], "tech@selectease.in")
        self.assertEqual(kwargs["json"]["to"][0]["email_address"]["address"], "guest@example.com")
        self.assertFalse(kwargs["allow_redirects"])

    @patch("payments.email_delivery.requests.post")
    def test_rejection_raises(self, post):
        post.return_value.status_code = 401
        with self.assertRaisesRegex(RuntimeError, "HTTP 401"):
            send_zeptomail(self.message, "<p>Confirmed</p>")

    @patch("payments.management.commands.test_zeptomail.send_zeptomail")
    def test_management_command(self, send):
        output = StringIO()
        call_command("test_zeptomail", "guest@example.com", stdout=output)
        self.assertEqual(send.call_args.args[0].to, ["guest@example.com"])
        self.assertIn("accepted", output.getvalue())

    @override_settings(ZEPTOMAIL_API_TOKEN="")
    def test_command_requires_token(self):
        with self.assertRaisesRegex(CommandError, "ZEPTOMAIL_API_TOKEN"):
            call_command("test_zeptomail", "guest@example.com")
