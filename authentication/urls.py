from django.urls import path

from . import views

urlpatterns = [
    path("google/start/", views.google_start, name="google-start"),
    path("google/callback/", views.google_callback, name="google-callback"),
    path("me/", views.current_user, name="current-user"),
    path("profile/", views.update_profile, name="update-profile"),
    path("token/refresh/", views.refresh_access_token, name="token-refresh"),
    path("logout/", views.logout_user, name="logout"),
]
