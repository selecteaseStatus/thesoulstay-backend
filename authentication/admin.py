from django.contrib import admin
from django.utils.html import format_html

from .models import GoogleIdentity, GuestProfile


@admin.register(GuestProfile)
class GuestProfileAdmin(admin.ModelAdmin):
    list_display = (
        "user",
        "google_email",
        "avatar_display",
        "phone_number",
        "is_complete",
        "created_at",
    )
    search_fields = (
        "user__username",
        "user__email",
        "user__first_name",
        "user__last_name",
        "google_email",
        "phone_number",
    )
    readonly_fields = ("created_at", "updated_at", "avatar_display")

    @admin.display(description="Profile Image")
    def avatar_display(self, obj):
        if obj.google_picture:
            return format_html(
                '<img src="{}" style="width: 34px; height: 34px; border-radius: 50%; object-fit: cover; border: 1px solid #ccc;" referrerpolicy="no-referrer" />',
                obj.google_picture,
            )
        initial = obj.avatar_initial
        return format_html(
            '<div style="width: 34px; height: 34px; border-radius: 50%; background: #4a5d4e; color: white; display: grid; place-items: center; font-weight: bold; font-size: 14px;">{}</div>',
            initial,
        )


@admin.register(GoogleIdentity)
class GoogleIdentityAdmin(admin.ModelAdmin):
    list_display = ("user", "google_sub", "created_at")
    search_fields = ("user__username", "user__email", "google_sub")
    readonly_fields = ("created_at",)
