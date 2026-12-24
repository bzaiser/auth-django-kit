import os
import sys

import django
from django.conf import settings
from django.core.management import call_command
from django.test import Client, TestCase

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DS_DIR = os.path.join(os.path.dirname(BASE_DIR), "django-design-studio")
for p in (BASE_DIR, DS_DIR):
    if p not in sys.path and os.path.isdir(p):
        sys.path.insert(0, p)

if not settings.configured:
    settings.configure(
        DEBUG=True,
        SECRET_KEY="test-auth-kit",
        DATABASES={"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}},
        INSTALLED_APPS=[
            "django.contrib.auth",
            "django.contrib.contenttypes",
            "django.contrib.sessions",
            "django.contrib.messages",
            "django.contrib.staticfiles",
            "design_studio",
            "auth_kit",
        ],
        MIDDLEWARE=[
            "django.contrib.sessions.middleware.SessionMiddleware",
            "django.middleware.common.CommonMiddleware",
            "django.middleware.csrf.CsrfViewMiddleware",
            "django.contrib.auth.middleware.AuthenticationMiddleware",
            "django.contrib.messages.middleware.MessageMiddleware",
        ],
        ROOT_URLCONF="tests.test_auth_kit",
        TEMPLATES=[{
            "BACKEND": "django.template.backends.django.DjangoTemplates",
            "APP_DIRS": True,
            "OPTIONS": {
                "context_processors": [
                    "django.template.context_processors.request",
                    "django.contrib.auth.context_processors.auth",
                    "django.contrib.messages.context_processors.messages",
                    "design_studio.context_processors.theme_context",
                ],
            },
        }],
        STATIC_URL="/static/",
        LOGIN_URL="auth_kit:login",
        LOGIN_REDIRECT_URL="/accounts/profile/",
    )
    django.setup()

from django.contrib.auth import get_user_model
from django.urls import include, path

urlpatterns = [
    path("design-studio/", include("design_studio.urls")),
    path("accounts/", include("auth_kit.urls")),
]


class AuthKitTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username="alice", password="pw", email="a@example.com")
        self.client = Client()

    def test_login_profile_update_and_token_generation(self):
        login_page = self.client.get("/accounts/login/")
        self.assertEqual(login_page.status_code, 200)

        self.client.force_login(self.user)
        prof_page = self.client.get("/accounts/profile/")
        self.assertEqual(prof_page.status_code, 200)
        self.assertContains(prof_page, "privacy_acknowledge")

        # Profile POST is blocked until privacy acknowledgement is saved
        blocked = self.client.post("/accounts/profile/", {"display_name": "Blocked"})
        self.assertEqual(blocked.status_code, 302)
        self.assertIn("gate=1", blocked["Location"])

        # Confirm privacy acknowledgement to unlock profile editing
        ack = self.client.post("/accounts/profile/privacy/", {"privacy_acknowledge": "1"})
        self.assertEqual(ack.status_code, 302)

        resp = self.client.post(
            "/accounts/profile/",
            {
                "display_name": "Alice Admin",
                "email": "alice@example.com",
                "first_name": "Alice",
                "last_name": "Admin",
                "phone": "+49 123",
                "timezone": "Europe/Berlin",
                "language": "de",
                "avatar_color": "#6610f2",
                "bio": "NAS Admin",
                "notify_email": "on",
            },
        )
        self.assertEqual(resp.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.email, "alice@example.com")
        self.assertEqual(self.user.auth_kit_profile.display_name, "Alice Admin")
        self.assertEqual(self.user.auth_kit_profile.initials, "AA")

        tok_resp = self.client.post("/accounts/profile/token/")
        self.assertEqual(tok_resp.status_code, 302)
        self.user.auth_kit_profile.refresh_from_db()
        self.assertEqual(len(self.user.auth_kit_profile.api_token), 48)


    def test_optional_self_registration_and_gdpr_consent(self):
        from auth_kit.models import ConsentLog

        # Disabled by default
        r_off = self.client.get("/accounts/register/")
        self.assertEqual(r_off.status_code, 404)

        with self.settings(AUTH_KIT_ALLOW_REGISTRATION=True):
            login_html = self.client.get("/accounts/login/").content.decode("utf-8")
            self.assertIn("/accounts/register/", login_html)

            r_get = self.client.get("/accounts/register/")
            self.assertEqual(r_get.status_code, 200)

            # Honeypot silently drops bot without creating user
            r_bot = self.client.post("/accounts/register/", {
                "_ak_website": "https://spam.example",
                "username": "botuser",
                "email": "bot@example.com",
                "password1": "StrongPass2026!",
                "password2": "StrongPass2026!",
                "privacy_acknowledge": "on",
            })
            self.assertEqual(r_bot.status_code, 302)
            self.assertFalse(get_user_model().objects.filter(username="botuser").exists())

            # Legitimate registration creates user, profile & ConsentLog
            r_ok = self.client.post("/accounts/register/", {
                "username": "clara",
                "email": "clara@example.com",
                "first_name": "Clara",
                "last_name": "Muster",
                "password1": "StrongPass2026!",
                "password2": "StrongPass2026!",
                "privacy_acknowledge": "on",
            })
            self.assertEqual(r_ok.status_code, 302)
            clara = get_user_model().objects.get(username="clara")
            self.assertIsNotNone(clara.auth_kit_profile.privacy_configured_at)
            self.assertTrue(
                ConsentLog.objects.filter(
                    user=clara, consent_key="privacy_policy_acknowledged", granted=True, source="registration"
                ).exists()
            )

    def test_five_language_b1_translations(self):
        from django.utils import translation

        expected = {
            "de": "Anmelden",
            "en": "Sign in",
            "fr": "Connexion",
            "es": "Iniciar sesión",
            "it": "Accedi",
        }
        for lang, label in expected.items():
            with translation.override(lang):
                resp = self.client.get("/accounts/login/")
                self.assertEqual(resp.status_code, 200)
                self.assertContains(resp, label)

    def test_no_missing_migrations(self):
        call_command("makemigrations", "auth_kit", "--check", "--dry-run", verbosity=0)


if __name__ == "__main__":
    from django.test.runner import DiscoverRunner
    call_command("migrate", verbosity=0)
    runner = DiscoverRunner(verbosity=2)
    sys.exit(bool(runner.run_tests(["tests.test_auth_kit"])))
