from django.core.management.base import BaseCommand, CommandError
from payments.models import Booking
from payments.notifications import send_booking_slack_notification
from payments.views import send_booking_confirmation


class Command(BaseCommand):
    help = "Resend booking confirmation email or Slack notification for a specific booking reference or all failed bookings."

    def add_arguments(self, parser):
        parser.add_argument(
            "reference",
            nargs="?",
            type=str,
            help="Booking reference (e.g. TSS-261116-1F7DF7)",
        )
        parser.add_argument(
            "--all-failed",
            action="store_true",
            help="Resend confirmation email for all bookings whose confirmation email was not sent or encountered an error",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Force resend even if a confirmation email was already marked as sent",
        )
        parser.add_argument(
            "--slack",
            action="store_true",
            help="Also send/resend the Slack notification for the booking",
        )

    def handle(self, *args, **options):
        reference = options.get("reference")
        all_failed = options.get("all_failed")
        force = options.get("force")
        send_slack = options.get("slack")

        if not reference and not all_failed:
            raise CommandError(
                "Please provide a booking reference (e.g. TSS-261116-1F7DF7) or specify --all-failed."
            )

        if reference:
            try:
                booking = Booking.objects.select_related("payment_attempt").get(
                    reference=reference
                )
            except Booking.DoesNotExist:
                raise CommandError(
                    f"Booking with reference '{reference}' does not exist."
                )

            # Handle Slack notification
            if send_slack:
                self.stdout.write(
                    f"Sending Slack notification for {reference}..."
                )
                if send_booking_slack_notification(booking):
                    self.stdout.write(
                        self.style.SUCCESS(
                            f"Successfully sent Slack notification for {reference}."
                        )
                    )
                else:
                    self.stderr.write(
                        self.style.ERROR(
                            f"Failed to send Slack notification for {reference}. Error: {booking.slack_notification_error}"
                        )
                    )

            # Handle Email
            if booking.confirmation_email_sent_at and not force:
                self.stdout.write(
                    self.style.WARNING(
                        f"Confirmation email for booking {reference} was already sent at {booking.confirmation_email_sent_at}. "
                        "Use --force to resend email."
                    )
                )
                return

            self.stdout.write(
                f"Sending confirmation email for {reference} to {booking.payment_attempt.guest_email}..."
            )
            success = send_booking_confirmation(booking)
            if success:
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Successfully sent confirmation email for {reference}."
                    )
                )
            else:
                self.stderr.write(
                    self.style.ERROR(
                        f"Failed to send confirmation email for {reference}. Error: {booking.confirmation_email_error}"
                    )
                )
            return

        if all_failed:
            failed_bookings = (
                Booking.objects.select_related("payment_attempt")
                .filter(confirmation_email_sent_at__isnull=True)
                .order_by("-created_at")
            )

            count = failed_bookings.count()
            if count == 0:
                self.stdout.write(
                    self.style.SUCCESS("No failed booking confirmation emails found.")
                )
                return

            self.stdout.write(
                f"Found {count} booking(s) pending confirmation email."
            )
            success_count = 0
            for booking in failed_bookings:
                self.stdout.write(
                    f"Resending confirmation email for {booking.reference} to {booking.payment_attempt.guest_email}..."
                )
                if send_booking_confirmation(booking):
                    success_count += 1
                    self.stdout.write(
                        self.style.SUCCESS(f"  -> Success: {booking.reference}")
                    )
                else:
                    self.stderr.write(
                        self.style.ERROR(
                            f"  -> Failed: {booking.reference}. Error: {booking.confirmation_email_error}"
                        )
                    )

            self.stdout.write(
                self.style.SUCCESS(
                    f"Processed {count} bookings: {success_count} succeeded, {count - success_count} failed."
                )
            )
