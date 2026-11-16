from django.conf import settings
from django.db import models


class GoogleIdentity(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="google_identity",
    )
    google_sub = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Google identity for {self.user}"


class GuestProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="guest_profile",
    )
    google_email = models.EmailField()
    google_picture = models.TextField(blank=True, help_text="Google account profile image URL")
    phone_country_code = models.CharField(max_length=8, default="+91")
    phone_number = models.CharField(max_length=24, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def is_complete(self) -> bool:
        return bool(self.phone_number)

    @property
    def avatar_initial(self) -> str:
        name = (self.user.get_full_name() or self.user.username or self.google_email or "U").strip()
        return name[0].upper() if name else "U"

    def __str__(self) -> str:
        return f"Guest profile for {self.user}"
