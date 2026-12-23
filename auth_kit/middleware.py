from django.conf import settings as django_settings
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import NoReverseMatch, reverse

from .models import UserProfile

DEFAULT_GATE_PREFIXES = (
    "/app/",
    "/domain/",
    "/lists/",
    "/calendar/",
    "/notify/",
    "/design-studio/",
    "/ops/",
)

ALLOWED_PREFIXES = (
    "/accounts/profile/",
    "/accounts/privacy/",
    "/accounts/logout/",
    "/accounts/login/",
    "/accounts/register/",
    "/accounts/password/",
    "/static/",
    "/media/",
)


class PrivacyConsentGateMiddleware:
    """
    Blocks access to internal app routes until a logged-in non-staff member
    has explicitly reviewed and confirmed their GDPR privacy preferences
    (`UserProfile.privacy_configured_at is not None`).
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user and user.is_authenticated:
            include_staff = bool(getattr(django_settings, "AUTH_KIT_PRIVACY_GATE_INCLUDE_STAFF", False))
            if include_staff or not user.is_staff:
                path = request.path or "/"
                if not any(path.startswith(p) for p in ALLOWED_PREFIXES):
                    gate_prefixes = getattr(
                        django_settings, "AUTH_KIT_PRIVACY_GATE_PREFIXES", DEFAULT_GATE_PREFIXES
                    )
                    if any(path.startswith(p) for p in gate_prefixes):
                        profile = UserProfile.for_user(user)
                        if profile.privacy_configured_at is None:
                            try:
                                target = reverse("auth_kit:profile") + "?tab=privacy&gate=1"
                            except NoReverseMatch:
                                target = "/accounts/profile/?tab=privacy&gate=1"
                            is_ajax = (
                                request.headers.get("X-Requested-With") == "XMLHttpRequest"
                                or "application/json" in (request.headers.get("Accept") or "")
                            )
                            if is_ajax:
                                return JsonResponse(
                                    {
                                        "ok": False,
                                        "error": "Bitte bestätigen Sie zuerst Ihre Datenschutz-Einstellungen.",
                                        "redirect_url": target,
                                    },
                                    status=403,
                                )
                            return redirect(target)
        return self.get_response(request)
