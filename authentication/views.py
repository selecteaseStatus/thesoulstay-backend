import json
import re
import secrets
from urllib.parse import urlencode

import requests
from django.conf import settings
from django.contrib.auth import get_user_model, logout
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.shortcuts import redirect
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST
from google.auth.transport import requests as google_requests
from google.oauth2 import id_token
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from .models import GoogleIdentity, GuestProfile

GOOGLE_AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"


def _configured() -> bool:
    return bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET)


def _frontend_redirect(path: str):
    return redirect(f"{settings.FRONTEND_URL}{path}")


def _cookie_options(max_age: int) -> dict:
    options = {
        "max_age": max_age,
        "httponly": True,
        "secure": settings.JWT_COOKIE_SECURE,
        "samesite": settings.JWT_COOKIE_SAMESITE,
        "path": "/",
    }
    if settings.JWT_COOKIE_DOMAIN:
        options["domain"] = settings.JWT_COOKIE_DOMAIN
    return options


def _set_auth_cookies(response: HttpResponse, user) -> None:
    refresh = RefreshToken.for_user(user)
    response.set_cookie(
        settings.JWT_ACCESS_COOKIE,
        str(refresh.access_token),
        **_cookie_options(
            int(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"].total_seconds())
        ),
    )
    response.set_cookie(
        settings.JWT_REFRESH_COOKIE,
        str(refresh),
        **_cookie_options(
            int(settings.SIMPLE_JWT["REFRESH_TOKEN_LIFETIME"].total_seconds())
        ),
    )


def _clear_auth_cookies(response: HttpResponse) -> None:
    delete_options = {
        "path": "/",
        "samesite": settings.JWT_COOKIE_SAMESITE,
    }
    if settings.JWT_COOKIE_DOMAIN:
        delete_options["domain"] = settings.JWT_COOKIE_DOMAIN
    response.delete_cookie(settings.JWT_ACCESS_COOKIE, **delete_options)
    response.delete_cookie(settings.JWT_REFRESH_COOKIE, **delete_options)


def _authenticated_user(request: HttpRequest):
    raw_token = request.COOKIES.get(settings.JWT_ACCESS_COOKIE)
    if not raw_token:
        return None
    try:
        token = AccessToken(raw_token)
        user = get_user_model().objects.filter(
            pk=token["user_id"], is_active=True
        ).first()
    except (TokenError, KeyError, TypeError, ValueError):
        return None
    return user


def _profile_payload(user, profile: GuestProfile) -> dict:
    name = user.get_full_name().strip() or user.username
    picture = (profile.google_picture or "").strip()
    initial = (name[0] if name else (profile.google_email or user.email or "U")[0]).upper()
    return {
        "name": name,
        "email": profile.google_email or user.email,
        "picture": picture,
        "initial": initial,
        "phone_country_code": profile.phone_country_code,
        "phone_number": profile.phone_number,
        "phone": f"{profile.phone_country_code} {profile.phone_number}".strip(),
        "profile_complete": profile.is_complete,
    }


@require_GET
def google_start(request: HttpRequest):
    if not _configured():
        return JsonResponse(
            {"detail": "Google login is not configured on the server."}, status=503
        )

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    request.session["google_oauth_state"] = state
    request.session["google_oauth_nonce"] = nonce

    query = urlencode(
        {
            "client_id": settings.GOOGLE_CLIENT_ID,
            "redirect_uri": settings.GOOGLE_REDIRECT_URI,
            "response_type": "code",
            "scope": "openid email profile",
            "state": state,
            "nonce": nonce,
            "prompt": "select_account",
        }
    )
    return redirect(f"{GOOGLE_AUTHORIZE_URL}?{query}")


@require_GET
def google_callback(request: HttpRequest):
    expected_state = request.session.pop("google_oauth_state", None)
    expected_nonce = request.session.pop("google_oauth_nonce", None)
    returned_state = request.GET.get("state")
    code = request.GET.get("code")

    if request.GET.get("error"):
        return _frontend_redirect("/login?error=access_denied")
    if not _configured() or not code or not expected_state or not secrets.compare_digest(expected_state, returned_state or ""):
        return _frontend_redirect("/login?error=invalid_oauth_response")

    try:
        token_response = requests.post(
            GOOGLE_TOKEN_URL,
            data={
                "code": code,
                "client_id": settings.GOOGLE_CLIENT_ID,
                "client_secret": settings.GOOGLE_CLIENT_SECRET,
                "redirect_uri": settings.GOOGLE_REDIRECT_URI,
                "grant_type": "authorization_code",
            },
            timeout=10,
        )
        token_response.raise_for_status()
        token_data = token_response.json()
        raw_id_token = token_data.get("id_token")
        claims = id_token.verify_oauth2_token(
            raw_id_token, google_requests.Request(), settings.GOOGLE_CLIENT_ID
        )
    except (requests.RequestException, ValueError, TypeError, KeyError):
        return _frontend_redirect("/login?error=verification_failed")

    if claims.get("nonce") != expected_nonce or not claims.get("email_verified"):
        return _frontend_redirect("/login?error=verification_failed")

    email = claims.get("email")
    subject = claims.get("sub")
    if not email or not subject:
        return _frontend_redirect("/login?error=missing_profile")

    User = get_user_model()
    identity = GoogleIdentity.objects.select_related("user").filter(google_sub=subject).first()
    user = identity.user if identity else User.objects.filter(email__iexact=email).first()
    if user is None:
        username = f"google_{subject}"[:150]
        user = User.objects.create_user(username=username, email=email)
    if identity is None:
        GoogleIdentity.objects.create(user=user, google_sub=subject)

    full_name = (claims.get("name") or "").strip()
    given_name = (claims.get("given_name") or "").strip()[:150]
    family_name = (claims.get("family_name") or "").strip()[:150]
    if not given_name and full_name:
        parts = full_name.split(" ", 1)
        given_name = parts[0][:150]
        family_name = parts[1][:150] if len(parts) > 1 else ""

    user.first_name = given_name
    user.last_name = family_name
    user.email = email
    user.save(update_fields=["first_name", "last_name", "email"])

    picture = (claims.get("picture") or "").strip()
    if not picture and token_data.get("access_token"):
        try:
            userinfo_res = requests.get(
                "https://www.googleapis.com/oauth2/v3/userinfo",
                headers={"Authorization": f"Bearer {token_data['access_token']}"},
                timeout=5,
            )
            if userinfo_res.ok:
                picture = (userinfo_res.json().get("picture") or "").strip()
        except Exception:
            pass

    profile, _ = GuestProfile.objects.get_or_create(
        user=user,
        defaults={
            "google_email": email,
            "google_picture": picture,
        },
    )
    profile.google_email = email
    if picture or not profile.google_picture:
        profile.google_picture = picture
    profile.save(update_fields=["google_email", "google_picture", "updated_at"])

    destination = "/account" if profile.is_complete else "/complete-profile"
    response = _frontend_redirect(destination)
    _set_auth_cookies(response, user)
    return response


@require_GET
def current_user(request: HttpRequest):
    user = _authenticated_user(request)
    if user is None:
        return JsonResponse({"authenticated": False}, status=401)
    profile, _ = GuestProfile.objects.get_or_create(
        user=user,
        defaults={"google_email": user.email},
    )
    return JsonResponse(
        {
            "authenticated": True,
            "user": _profile_payload(user, profile),
        }
    )


@csrf_exempt
@require_POST
def update_profile(request: HttpRequest):
    user = _authenticated_user(request)
    if user is None:
        return JsonResponse({"detail": "Authentication required."}, status=401)

    try:
        payload = json.loads(request.body or b"{}")
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse({"detail": "Invalid JSON body."}, status=400)

    country_code = str(payload.get("phone_country_code", "+91")).strip()
    phone_number = re.sub(r"[\s()-]", "", str(payload.get("phone_number", "")))
    if not re.fullmatch(r"\+\d{1,4}", country_code):
        return JsonResponse({"detail": "Choose a valid country code."}, status=400)
    if not re.fullmatch(r"\d{6,15}", phone_number):
        return JsonResponse(
            {"detail": "Enter a valid phone number with 6 to 15 digits."},
            status=400,
        )

    profile, _ = GuestProfile.objects.get_or_create(
        user=user,
        defaults={"google_email": user.email},
    )
    profile.phone_country_code = country_code
    profile.phone_number = phone_number
    profile.save(update_fields=["phone_country_code", "phone_number", "updated_at"])
    return JsonResponse({"ok": True, "user": _profile_payload(user, profile)})


@csrf_exempt
@require_POST
def refresh_access_token(request: HttpRequest):
    raw_token = request.COOKIES.get(settings.JWT_REFRESH_COOKIE)
    if not raw_token:
        return JsonResponse({"detail": "Refresh token is missing."}, status=401)
    try:
        refresh = RefreshToken(raw_token)
        user = get_user_model().objects.filter(
            pk=refresh["user_id"], is_active=True
        ).first()
        if user is None:
            raise TokenError("User is unavailable")
    except (TokenError, KeyError, TypeError, ValueError):
        response = JsonResponse({"detail": "Refresh token is invalid."}, status=401)
        _clear_auth_cookies(response)
        return response

    response = JsonResponse({"ok": True})
    response.set_cookie(
        settings.JWT_ACCESS_COOKIE,
        str(refresh.access_token),
        **_cookie_options(
            int(settings.SIMPLE_JWT["ACCESS_TOKEN_LIFETIME"].total_seconds())
        ),
    )
    return response


@csrf_exempt
@require_POST
def logout_user(request: HttpRequest):
    logout(request)
    response = JsonResponse({"ok": True})
    _clear_auth_cookies(response)
    return response
