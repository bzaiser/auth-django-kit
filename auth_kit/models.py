import secrets

from django.conf import settings
from django.core.signing import TimestampSigner
from django.db import models

PRIVACY_POLICY_VERSION = "2026-12"

PRIVACY_CONSENT_SPECS = [
    {
        "key": "privacy_public_profile",
        "icon": "bi-person-vcard",
        "title": "Öffentliches Personen-Profil",
        "declaration": (
            "Ich willige ein, dass mein Name, meine Rolle/Funktion und meine Kurzbiografie auf der "
            "öffentlichen Webseite angezeigt werden (Art. 6 Abs. 1 lit. a DSGVO). Widerruf jederzeit möglich."
        ),
    },
    {
        "key": "privacy_public_photos",
        "icon": "bi-camera",
        "title": "Profilbild & Veranstaltungsfotos",
        "declaration": (
            "Ich willige in die Veröffentlichung meines Profilfotos sowie von Fotos aus Veranstaltungen "
            "und Kursen auf der Webseite und in Druckprogrammen ein (§ 22 KUG, Art. 6 Abs. 1 lit. a DSGVO)."
        ),
    },
    {
        "key": "privacy_public_artworks",
        "icon": "bi-palette",
        "title": "Eigene Werke / Galerie öffentlich zeigen",
        "declaration": (
            "Ich gestatte die öffentliche Präsentation meiner als „Öffentlich“ markierten Werke in der "
            "Online-Galerie und auf meiner öffentlichen Profilseite."
        ),
    },
    {
        "key": "privacy_show_online",
        "icon": "bi-broadcast",
        "title": "Online- & Aktivitätsstatus",
        "declaration": (
            "Zeigt anderen angemeldeten Mitgliedern im internen Bereich an, wann ich zuletzt aktiv war."
        ),
    },
    {
        "key": "privacy_newsletter",
        "icon": "bi-envelope-heart",
        "title": "Newsletter & Vereinsinfos per E-Mail",
        "declaration": (
            "Ich möchte Rundmails, Veranstaltungshinweise und Newsletter per E-Mail erhalten. "
            "Abmeldung jederzeit hier oder über den 1-Klick-Abmeldelink in jeder Mail möglich."
        ),
    },
]

CONTACT_VISIBILITY_CHOICES = [
    ("none", "Niemand (nur Vorstand / Verwaltung)"),
    ("internal", "Nur angemeldete Mitglieder (Standard)"),
    ("public", "Öffentlich (z. B. als Ansprechpartner / Dozent)"),
]


class UserProfile(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="auth_kit_profile",
    )
    display_name = models.CharField(max_length=80, blank=True, default="")
    phone = models.CharField(max_length=40, blank=True, default="")
    timezone = models.CharField(max_length=64, blank=True, default="Europe/Berlin")
    language = models.CharField(max_length=16, blank=True, default="de")
    bio = models.TextField(blank=True, default="")
    avatar = models.FileField(upload_to="auth_kit/avatars/", blank=True, null=True)
    avatar_color = models.CharField(max_length=16, blank=True, default="#0d6efd")
    notify_email = models.BooleanField(default=True)
    api_token = models.CharField(max_length=64, blank=True, default="")

    # DSGVO / Privacy toggles (Opt-In by default for public disclosure)
    privacy_public_profile = models.BooleanField(default=False)
    privacy_public_photos = models.BooleanField(default=False)
    privacy_public_artworks = models.BooleanField(default=False)
    privacy_contact_visibility = models.CharField(
        max_length=16,
        choices=CONTACT_VISIBILITY_CHOICES,
        default="internal",
    )
    privacy_show_online = models.BooleanField(default=False)
    privacy_newsletter = models.BooleanField(default=False)
    privacy_configured_at = models.DateTimeField(null=True, blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    @classmethod
    def for_user(cls, user):
        profile, _ = cls.objects.get_or_create(user=user)
        return profile

    def regenerate_token(self) -> str:
        self.api_token = secrets.token_hex(24)
        self.save(update_fields=["api_token", "updated_at"])
        return self.api_token

    def make_unsubscribe_token(self) -> str:
        signer = TimestampSigner(salt="auth_kit.newsletter.unsubscribe")
        return signer.sign(str(self.user_id))

    @staticmethod
    def verify_unsubscribe_token(token: str, max_age: int = 60 * 60 * 24 * 365) -> int | None:
        signer = TimestampSigner(salt="auth_kit.newsletter.unsubscribe")
        try:
            raw = signer.unsign(token, max_age=max_age)
            return int(raw)
        except Exception:
            return None

    @property
    def initials(self) -> str:
        name = (self.display_name or self.user.get_full_name() or self.user.username or "U").strip()
        parts = [p[0].upper() for p in name.split() if p]
        return "".join(parts[:2]) or "U"

    def __str__(self):
        return f"Profile({self.user})"


class ConsentLog(models.Model):
    """Immutable GDPR Art. 7(1) audit trail for user consent grants & revocations."""

    SOURCE_CHOICES = [
        ("profile", "Profil-Einstellungen"),
        ("registration", "Registrierung"),
        ("opt_out_link", "1-Klick Abmeldelink"),
        ("admin", "Verwaltung"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="consent_logs",
    )
    consent_key = models.CharField(max_length=64, db_index=True)
    granted = models.BooleanField()
    value_label = models.CharField(max_length=64, blank=True, default="")
    policy_version = models.CharField(max_length=24, default=PRIVACY_POLICY_VERSION)
    text_snapshot = models.TextField(blank=True, default="")
    source = models.CharField(max_length=24, choices=SOURCE_CHOICES, default="profile")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        state = "erteilt" if self.granted else "widerrufen"
        return f"Consent({self.user_id}:{self.consent_key}={state})"
