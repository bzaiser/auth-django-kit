import hashlib
import json

from django.apps import apps
from django.conf import settings as django_settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login as auth_login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView, PasswordChangeView
from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render, resolve_url
from django.template import TemplateDoesNotExist
from django.template.loader import get_template
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.module_loading import import_string
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from .forms import UserProfileForm, UserRegistrationForm
from .models import (
    CONTACT_VISIBILITY_CHOICES,
    PRIVACY_CONSENT_SPECS,
    PRIVACY_POLICY_VERSION,
    ConsentLog,
    UserProfile,
)


class StudioLoginView(LoginView):
    template_name = "auth_kit/login.html"
    redirect_authenticated_user = True

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["allow_registration"] = bool(getattr(django_settings, "AUTH_KIT_ALLOW_REGISTRATION", False))
        return ctx

    def form_valid(self, form):
        resp = super().form_valid(form)
        remember = self.request.POST.get("remember_me") in ("1", "on", "true", "yes")
        if remember:
            age = getattr(django_settings, "SESSION_COOKIE_AGE", 60 * 60 * 8)
            self.request.session.set_expiry(age)
        else:
            # Session ends immediately when the browser is closed
            self.request.session.set_expiry(0)
        return resp


def _get_reg_client_ip(request) -> str:
    try:
        from ops_kit.security_monitor import get_client_ip
        return get_client_ip(request) or "unknown"
    except Exception:
        return (request.META.get("REMOTE_ADDR") or "unknown").strip() or "unknown"


def register_view(request):
    """Optional GDPR-compliant self-registration enabled via AUTH_KIT_ALLOW_REGISTRATION=True."""
    if not bool(getattr(django_settings, "AUTH_KIT_ALLOW_REGISTRATION", False)):
        raise Http404("Registrierung ist nicht aktiviert.")
    if request.user.is_authenticated:
        return redirect(getattr(django_settings, "LOGIN_REDIRECT_URL", "/app/") or "/app/")

    if request.method == "POST":
        # Honeypot check (silent drop)
        if (request.POST.get("_ak_website") or "").strip():
            messages.success(request, _("Konto erfolgreich erstellt."))
            return redirect("auth_kit:login")

        # IP rate limit (max 5 registrations / hour per IP hash)
        ip = _get_reg_client_ip(request)
        rl_key = f"auth_kit:reg:{hashlib.sha256(ip.encode('utf-8')).hexdigest()[:24]}"
        max_per_hour = int(getattr(django_settings, "AUTH_KIT_REGISTER_RATE_LIMIT", 5) or 5)
        cnt = int(cache.get(rl_key) or 0)
        if max_per_hour > 0 and cnt >= max_per_hour:
            messages.error(request, _("Zu viele Registrierungen in kurzer Zeit. Bitte versuchen Sie es später erneut."))
            return render(request, "auth_kit/register.html", {"form": UserRegistrationForm(request.POST)}, status=429)

        form = UserRegistrationForm(request.POST)
        if form.is_valid():
            user = form.save()
            profile = UserProfile.for_user(user)
            profile.display_name = (user.get_full_name() or user.username)[:80]
            profile.privacy_configured_at = timezone.now()
            profile.save(update_fields=["display_name", "privacy_configured_at", "updated_at"])
            ConsentLog.objects.create(
                user=user,
                consent_key="privacy_policy_acknowledged",
                granted=True,
                policy_version=PRIVACY_POLICY_VERSION,
                text_snapshot="Kenntnisnahme der Datenschutzerklärung & Einwilligung bei Registrierung (Art. 6 Abs. 1 lit. a / Art. 13 DSGVO).",
                source="registration",
            )
            cache.set(rl_key, cnt + 1, timeout=3600)
            try:
                from ops_kit.models import log_audit
                log_audit(user, "auth.register", target=user.username, details="Selbst-Registrierung", request=request)
            except Exception:
                pass
            auth_login(request, user, backend="django.contrib.auth.backends.ModelBackend")
            messages.success(request, _("Willkommen! Ihr Konto wurde erfolgreich erstellt."))
            return redirect(getattr(django_settings, "LOGIN_REDIRECT_URL", "/app/") or "/app/")
    else:
        form = UserRegistrationForm()

    return render(
        request,
        "auth_kit/register.html",
        {
            "form": form,
            "has_site_kit": apps.is_installed("site_kit"),
        },
    )


class StudioLogoutView(LogoutView):
    next_page = None

    def get_default_redirect_url(self):
        configured = getattr(django_settings, "LOGOUT_REDIRECT_URL", None)
        if configured:
            return resolve_url(configured)
        if apps.is_installed("site_kit"):
            try:
                return resolve_url("site_kit:home")
            except Exception:
                pass
        return resolve_url("auth_kit:login")

    def dispatch(self, request, *args, **kwargs):
        resp = super().dispatch(request, *args, **kwargs)
        try:
            request.session.flush()
        except Exception:
            pass
        cookie_name = getattr(django_settings, "SESSION_COOKIE_NAME", "sessionid")
        resp.delete_cookie(cookie_name)
        return resp


class StudioPasswordChangeView(PasswordChangeView):
    template_name = "auth_kit/password_change.html"
    success_url = reverse_lazy("auth_kit:profile")

    def form_valid(self, form):
        messages.success(self.request, _("Passwort erfolgreich geändert."))
        return super().form_valid(form)


@login_required
def profile_view(request):
    profile = UserProfile.for_user(request.user)
    include_staff = bool(getattr(django_settings, "AUTH_KIT_PRIVACY_GATE_INCLUDE_STAFF", False))
    privacy_gate_active = (include_staff or not request.user.is_staff) and (
        profile.privacy_configured_at is None
    )

    domain_person = None
    domain_addresses = []
    has_domain_contact_tab = False
    handle_domain_post = None
    try:
        from domain_kit.views import get_self_service_person, handle_self_service_post

        has_domain_contact_tab = True
        domain_person = get_self_service_person(request.user, auto_link=True)
        handle_domain_post = handle_self_service_post
    except Exception:
        pass

    if request.method == "POST":
        if privacy_gate_active:
            messages.warning(
                request,
                _("Bitte prüfen und bestätigen Sie zuerst Ihre Datenschutz-Einstellungen."),
            )
            return redirect(reverse("auth_kit:profile") + "?tab=privacy&gate=1")
        post_action = (request.POST.get("action") or "").strip()
        if (
            handle_domain_post
            and post_action in ("save_contact", "create_address", "update_address", "delete_address")
        ):
            handle_domain_post(request, domain_person)
            return redirect(reverse("auth_kit:profile") + "?tab=contact")

        form = UserProfileForm(request.POST, request.FILES, instance=profile, user=request.user)
        if form.is_valid():
            form.save()
            if domain_person and request.user.email and domain_person.email != request.user.email:
                domain_person.email = request.user.email[:140]
                domain_person.save(update_fields=["email"])
            messages.success(request, _("Benutzerprofil gespeichert."))
            return redirect("auth_kit:profile")
    else:
        form = UserProfileForm(instance=profile, user=request.user)

    if domain_person is not None:
        domain_addresses = list(domain_person.addresses.all())

    privacy_items = []
    latest_by_key = {}
    for cl in ConsentLog.objects.filter(user=request.user)[:60]:
        latest_by_key.setdefault(cl.consent_key, cl)
    for spec in PRIVACY_CONSENT_SPECS:
        key = spec["key"]
        privacy_items.append({
            "key": key,
            "icon": spec["icon"],
            "title": spec["title"],
            "declaration": spec["declaration"],
            "checked": bool(getattr(profile, key, False)),
            "last_log": latest_by_key.get(key),
        })

    ctx = {
        "form": form,
        "profile": profile,
        "privacy_gate_active": privacy_gate_active,
        "has_domain_contact_tab": has_domain_contact_tab,
        "domain_person": domain_person,
        "domain_addresses": domain_addresses,
        "privacy_items": privacy_items,
        "contact_visibility_choices": CONTACT_VISIBILITY_CHOICES,
        "consent_logs": ConsentLog.objects.filter(user=request.user)[:20],
        "privacy_policy_version": PRIVACY_POLICY_VERSION,
        "session_hours": max(1, int(getattr(django_settings, "SESSION_COOKIE_AGE", 28800) // 3600)),
    }
    app_tpl = (getattr(django_settings, "AUTH_KIT_APP_TAB_TEMPLATE", "") or "").strip() or "auth_kit/app_settings_tab.html"
    try:
        get_template(app_tpl)
        ctx["app_tab_template"] = app_tpl
        ctx["app_tab_label"] = getattr(django_settings, "AUTH_KIT_APP_TAB_LABEL", _("App-Einstellungen"))
        ctx["app_tab_icon"] = getattr(django_settings, "AUTH_KIT_APP_TAB_ICON", "bi-sliders")
        extra_ctx_fn = getattr(django_settings, "AUTH_KIT_APP_TAB_CONTEXT", None)
        if isinstance(extra_ctx_fn, str) and extra_ctx_fn.strip():
            extra_ctx_fn = import_string(extra_ctx_fn.strip())
        if callable(extra_ctx_fn):
            extra = extra_ctx_fn(request)
            if isinstance(extra, dict):
                ctx.update(extra)
    except TemplateDoesNotExist:
        pass
    if request.user.is_staff:
        try:
            from ops_kit.views import get_backups_context, get_updates_context
            ctx.update(get_updates_context())
            ctx.update(get_backups_context())
        except Exception:
            pass
        try:
            from design_studio.views import get_branding_editor_context
            ctx.update(get_branding_editor_context())
        except Exception:
            pass
        try:
            from commerce_kit.models import CommerceSettings
            ctx["commerce_cfg"] = CommerceSettings.get_solo()
        except Exception:
            pass
        show_seed_wizard_btn = False
        if apps.is_installed("seed_kit"):
            try:
                from seed_kit.models import SetupWizardState
                ws = SetupWizardState.get_solo()
                has_existing_pages = False
                if apps.is_installed("site_kit"):
                    from site_kit.models import PublicPage
                    has_existing_pages = PublicPage.objects.count() >= 2
                show_seed_wizard_btn = not (ws.is_completed or ws.hide_on_start or has_existing_pages)
            except Exception:
                show_seed_wizard_btn = False
        ctx["show_seed_wizard_btn"] = show_seed_wizard_btn
    return render(request, "auth_kit/profile.html", ctx)


@login_required
@require_POST
def privacy_save_view(request):
    profile = UserProfile.for_user(request.user)
    was_unconfigured = profile.privacy_configured_at is None
    include_staff = bool(getattr(django_settings, "AUTH_KIT_PRIVACY_GATE_INCLUDE_STAFF", False))
    require_ack = was_unconfigured and (include_staff or not request.user.is_staff)
    ack_checked = request.POST.get("privacy_acknowledge") in ("1", "on", "true", "yes")
    if require_ack and not ack_checked:
        messages.error(
            request,
            _("Bitte bestätigen Sie die Kenntnisnahme der Datenschutzerklärung, um Ihren Bereich freizuschalten."),
        )
        return redirect(reverse("auth_kit:profile") + "?tab=privacy&gate=1")

    changed = 0
    for spec in PRIVACY_CONSENT_SPECS:
        key = spec["key"]
        old_val = bool(getattr(profile, key, False))
        new_val = request.POST.get(key) in ("1", "on", "true", "yes")
        if old_val != new_val or was_unconfigured:
            setattr(profile, key, new_val)
            ConsentLog.objects.create(
                user=request.user,
                consent_key=key,
                granted=new_val,
                policy_version=PRIVACY_POLICY_VERSION,
                text_snapshot=spec["declaration"],
                source="profile",
            )
            changed += 1

    new_cv = (request.POST.get("privacy_contact_visibility") or profile.privacy_contact_visibility or "internal").strip()
    valid_cv = dict(CONTACT_VISIBILITY_CHOICES)
    if new_cv in valid_cv and (new_cv != profile.privacy_contact_visibility or was_unconfigured):
        profile.privacy_contact_visibility = new_cv
        ConsentLog.objects.create(
            user=request.user,
            consent_key="privacy_contact_visibility",
            granted=(new_cv != "none"),
            value_label=valid_cv[new_cv],
            policy_version=PRIVACY_POLICY_VERSION,
            text_snapshot=f"Kontaktdaten-Sichtbarkeit: {valid_cv[new_cv]}",
            source="profile",
        )
        changed += 1

    if was_unconfigured and ack_checked:
        ConsentLog.objects.create(
            user=request.user,
            consent_key="privacy_policy_acknowledged",
            granted=True,
            policy_version=PRIVACY_POLICY_VERSION,
            text_snapshot="Kenntnisnahme der Datenschutzerklärung (Art. 13 DSGVO) & Prüfung der Einwilligungen.",
            source="profile",
        )

    profile.privacy_configured_at = timezone.now()
    profile.save()
    if was_unconfigured and (include_staff or not request.user.is_staff):
        messages.success(
            request,
            _("Vielen Dank! Ihre Datenschutz-Einstellungen wurden gespeichert und Ihr Mitgliederbereich ist freigeschaltet."),
        )
        return redirect(getattr(django_settings, "LOGIN_REDIRECT_URL", "/app/") or "/app/")
    messages.success(request, _("Datenschutz- & Einwilligungs-Einstellungen wurden protokolliert und gespeichert."))
    return redirect(reverse("auth_kit:profile") + "?tab=privacy")


@login_required
def export_my_data_view(request):
    """GDPR Art. 15 & Art. 20 self-service personal data export (JSON)."""
    user = request.user
    profile = UserProfile.for_user(user)
    payload = {
        "exported_at": timezone.now().isoformat(),
        "account": {
            "username": user.username,
            "first_name": user.first_name,
            "last_name": user.last_name,
            "email": user.email,
            "date_joined": user.date_joined.isoformat() if user.date_joined else "",
            "last_login": user.last_login.isoformat() if user.last_login else "",
        },
        "profile": {
            "display_name": profile.display_name,
            "phone": profile.phone,
            "bio": profile.bio,
            "language": profile.language,
            "timezone": profile.timezone,
            "privacy_public_profile": profile.privacy_public_profile,
            "privacy_public_photos": profile.privacy_public_photos,
            "privacy_public_artworks": profile.privacy_public_artworks,
            "privacy_contact_visibility": profile.privacy_contact_visibility,
            "privacy_show_online": profile.privacy_show_online,
            "privacy_newsletter": profile.privacy_newsletter,
            "privacy_configured_at": profile.privacy_configured_at.isoformat() if profile.privacy_configured_at else None,
        },
        "consent_history": [
            {
                "consent_key": cl.consent_key,
                "granted": cl.granted,
                "value_label": cl.value_label,
                "policy_version": cl.policy_version,
                "source": cl.source,
                "created_at": cl.created_at.isoformat(),
                "text_snapshot": cl.text_snapshot,
            }
            for cl in ConsentLog.objects.filter(user=user)
        ],
    }

    if apps.is_installed("list_kit"):
        try:
            from list_kit.models import Entry
            payload["entries"] = [
                {
                    "id": str(e.id),
                    "collection": e.collection.title,
                    "title": e.title,
                    "visibility": e.visibility,
                    "created_at": e.created_at.isoformat() if e.created_at else "",
                }
                for e in Entry.objects.filter(created_by=user).select_related("collection")[:200]
            ]
        except Exception:
            pass

    resp = HttpResponse(
        json.dumps(payload, ensure_ascii=False, indent=2),
        content_type="application/json; charset=utf-8",
    )
    resp["Content-Disposition"] = f'attachment; filename="meine-daten-{user.username}.json"'
    return resp


@login_required
@require_POST
def request_deletion_view(request):
    """GDPR Art. 17 deletion request: logs consent revocation & notifies admins if notify_kit is installed."""
    reason = (request.POST.get("reason") or "").strip()[:400]
    ConsentLog.objects.create(
        user=request.user,
        consent_key="account_deletion_request",
        granted=False,
        policy_version=PRIVACY_POLICY_VERSION,
        text_snapshot=f"Löschanfrage (Art. 17 DSGVO): {reason or 'Ohne Angabe'}",
        source="profile",
    )
    if apps.is_installed("notify_kit"):
        try:
            from notify_kit.services import notify_user
            User = get_user_model()
            for admin in User.objects.filter(is_staff=True, is_active=True)[:5]:
                notify_user(
                    admin,
                    title=f"DSGVO-Löschanfrage: {request.user.get_full_name() or request.user.username}",
                    message=f"Benutzer @{request.user.username} ({request.user.email}) hat eine Löschung / Beendigung nach Art. 17 DSGVO angefragt. Hinweis: {reason or '—'}",
                    level="warning",
                )
        except Exception:
            pass
    messages.info(
        request,
        _("Ihre Löschanfrage nach Art. 17 DSGVO wurde protokolliert und an die Verwaltung übermittelt."),
    )
    return redirect(reverse("auth_kit:profile") + "?tab=privacy")


@csrf_exempt
def newsletter_unsubscribe_view(request, token: str):
    """RFC 8058 1-Click Newsletter Opt-Out (GET or POST, no login required)."""
    uid = UserProfile.verify_unsubscribe_token(token)
    user = None
    if uid is not None:
        user = get_user_model().objects.filter(pk=uid).first()
    if not user:
        return render(request, "auth_kit/newsletter_unsubscribed.html", {"valid": False}, status=400)

    profile = UserProfile.for_user(user)
    resubscribe = request.method == "POST" and request.POST.get("action") == "resubscribe"
    new_state = bool(resubscribe)
    if profile.privacy_newsletter != new_state:
        profile.privacy_newsletter = new_state
        profile.save(update_fields=["privacy_newsletter", "updated_at"])
        ConsentLog.objects.create(
            user=user,
            consent_key="privacy_newsletter",
            granted=new_state,
            policy_version=PRIVACY_POLICY_VERSION,
            text_snapshot="Newsletter per 1-Klick-Link " + ("erneut aktiviert." if new_state else "abgemeldet."),
            source="opt_out_link",
        )
    return render(
        request,
        "auth_kit/newsletter_unsubscribed.html",
        {"valid": True, "user_obj": user, "subscribed": new_state, "token": token},
    )


@login_required
@require_POST
def regenerate_token_view(request):
    profile = UserProfile.for_user(request.user)
    profile.regenerate_token()
    messages.success(request, _("Neuer API-Token generiert."))
    return redirect("auth_kit:profile")
