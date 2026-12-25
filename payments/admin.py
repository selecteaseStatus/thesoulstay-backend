from datetime import timedelta

from django import forms
from django.contrib import admin, messages
from django.db.models import Q
from django.utils import timezone
from django.utils.html import format_html

from .models import Booking, BookingNight, BookingSetting, DateBlock, PaymentAttempt
from .notifications import send_booking_slack_notification
from .views import _release_expired_holds, send_booking_confirmation


class DateBlockForm(forms.ModelForm):
    class Meta:
        model = DateBlock
        fields = ("start_date", "end_date", "reason")
        widgets = {
            "start_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "end_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        }

    def clean(self):
        cleaned = super().clean()
        start, end = cleaned.get("start_date"), cleaned.get("end_date")
        if not start or not end:
            return cleaned
        if end < start:
            raise forms.ValidationError("The last night must be on or after the first night.")
        if (end - start).days > 3659:
            raise forms.ValidationError("Select a range of up to 10 years.")
        expired = Q(payment_attempt__status=PaymentAttempt.Status.CREATED,
                    payment_attempt__expires_at__lt=timezone.now())
        conflict = BookingNight.objects.filter(date__range=(start, end)).exclude(expired).first()
        if conflict:
            raise forms.ValidationError(f"{conflict.date} is already booked, held, or blocked.")
        return cleaned


@admin.register(DateBlock)
class DateBlockAdmin(admin.ModelAdmin):
    form = DateBlockForm
    list_display = ("start_date", "end_date", "reason", "created_at")
    readonly_fields = ("created_at",)

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (("start_date", "end_date") if obj else ())

    def save_model(self, request, obj, form, change):
        _release_expired_holds()
        super().save_model(request, obj, form, change)
        if not change:
            BookingNight.objects.bulk_create([
                BookingNight(date=obj.start_date + timedelta(days=offset), date_block=obj)
                for offset in range((obj.end_date - obj.start_date).days + 1)
            ])


@admin.register(BookingSetting)
class BookingSettingAdmin(admin.ModelAdmin):
    list_display = (
        "__str__",
        "base_price",
        "is_per_night",
        "slack_notifications_enabled",
        "has_slack_webhook",
        "updated_at",
    )
    fieldsets = (
        (
            "Pricing Configuration",
            {
                "fields": ("base_price", "is_per_night", "currency"),
                "description": (
                    "Set the customer booking price. If 'Is per night' is checked, "
                    "total price = Base Price × Nights. If unchecked, base price is charged as a flat fee."
                ),
            },
        ),
        (
            "Slack Notifications",
            {
                "fields": ("slack_notifications_enabled", "slack_webhook_url"),
                "description": (
                    "Configure instant notifications when a customer completes a booking. "
                    "If Webhook URL is left blank here, it falls back to SLACK_WEBHOOK_URL from .env."
                ),
            },
        ),
        (
            "Metadata",
            {
                "fields": ("updated_at",),
                "classes": ("collapse",),
            },
        ),
    )
    readonly_fields = ("updated_at",)

    def has_add_permission(self, request):
        if BookingSetting.objects.exists():
            return False
        return super().has_add_permission(request)

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(description="Slack Webhook", boolean=True)
    def has_slack_webhook(self, obj):
        from django.conf import settings

        return bool(obj.slack_webhook_url or getattr(settings, "SLACK_WEBHOOK_URL", ""))


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = (
        "reference",
        "guest_name",
        "check_in",
        "check_out",
        "nights",
        "amount_display",
        "document_link",
        "status",
        "email_status",
        "slack_status",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = (
        "reference",
        "payment_attempt__guest_name",
        "payment_attempt__guest_email",
        "payment_attempt__guest_phone",
        "payment_attempt__razorpay_payment_id",
        "payment_attempt__razorpay_order_id",
    )
    readonly_fields = (
        "reference",
        "payment_attempt",
        "user",
        "document_link",
        "confirmation_email_sent_at",
        "confirmation_email_error",
        "slack_notification_sent_at",
        "slack_notification_error",
        "created_at",
    )
    actions = ["resend_confirmation_email", "resend_slack_notification"]

    @admin.display(description="Guest")
    def guest_name(self, obj):
        return obj.payment_attempt.guest_name

    @admin.display(description="Check-in")
    def check_in(self, obj):
        return obj.payment_attempt.check_in

    @admin.display(description="Check-out")
    def check_out(self, obj):
        return obj.payment_attempt.check_out

    @admin.display(description="Nights")
    def nights(self, obj):
        return max(
            (obj.payment_attempt.check_out - obj.payment_attempt.check_in).days, 1
        )

    @admin.display(description="Amount")
    def amount_display(self, obj):
        return f"₹{obj.payment_attempt.amount / 100:,.2f}"

    @admin.display(description="Email Status")
    def email_status(self, obj):
        if obj.confirmation_email_sent_at:
            return format_html('<span style="color: #2e7d32; font-weight: bold;">✓ Sent</span>')
        if obj.confirmation_email_error:
            return format_html(
                '<span style="color: #c62828; font-weight: bold;" title="{}">✗ Failed</span>',
                obj.confirmation_email_error[:120],
            )
        return format_html('<span style="color: #ef6c00;">Pending</span>')

    @admin.display(description="Slack Status")
    def slack_status(self, obj):
        if obj.slack_notification_sent_at:
            return format_html('<span style="color: #2e7d32; font-weight: bold;">✓ Sent</span>')
        if obj.slack_notification_error:
            return format_html(
                '<span style="color: #c62828; font-weight: bold;" title="{}">✗ Failed</span>',
                obj.slack_notification_error[:120],
            )
        return format_html('<span style="color: #ef6c00;">Pending</span>')

    @admin.display(description="Guest ID Proof")
    def document_link(self, obj):
        doc = obj.payment_attempt.document_file
        if not doc:
            return format_html('<span style="color: #999;">—</span>')
        doc_label = obj.payment_attempt.document_type.title() or "Document"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer" style="font-weight: 600; color: #1565c0;">📎 View {}</a>',
            doc.url,
            doc_label,
        )

    @admin.action(description="Resend confirmation email to selected bookings")
    def resend_confirmation_email(self, request, queryset):
        success_count = 0
        for booking in queryset:
            if send_booking_confirmation(booking):
                success_count += 1
        self.message_user(
            request,
            f"Successfully resent confirmation email for {success_count} of {queryset.count()} booking(s).",
            level=(
                messages.SUCCESS
                if success_count == queryset.count()
                else messages.WARNING
            ),
        )

    @admin.action(description="Send / Resend Slack notification to selected bookings")
    def resend_slack_notification(self, request, queryset):
        success_count = 0
        for booking in queryset:
            if send_booking_slack_notification(booking):
                success_count += 1
        self.message_user(
            request,
            f"Successfully sent Slack notification for {success_count} of {queryset.count()} booking(s).",
            level=(
                messages.SUCCESS
                if success_count == queryset.count()
                else messages.WARNING
            ),
        )


@admin.register(PaymentAttempt)
class PaymentAttemptAdmin(admin.ModelAdmin):
    list_display = (
        "razorpay_order_id",
        "guest_name",
        "guest_email",
        "guest_phone",
        "amount_display",
        "document_link",
        "status",
        "check_in",
        "check_out",
        "created_at",
    )
    list_filter = ("status", "created_at")
    search_fields = (
        "razorpay_order_id",
        "razorpay_payment_id",
        "receipt",
        "guest_name",
        "guest_email",
        "guest_phone",
    )
    readonly_fields = [f.name for f in PaymentAttempt._meta.fields] + ["document_link"]

    @admin.display(description="Amount")
    def amount_display(self, obj):
        return f"₹{obj.amount / 100:,.2f}"

    @admin.display(description="Guest ID Proof")
    def document_link(self, obj):
        if not obj.document_file:
            return format_html('<span style="color: #999;">—</span>')
        doc_label = obj.document_type.title() or "Document"
        return format_html(
            '<a href="{}" target="_blank" rel="noopener noreferrer" style="font-weight: 600; color: #1565c0;">📎 View {}</a>',
            obj.document_file.url,
            doc_label,
        )
