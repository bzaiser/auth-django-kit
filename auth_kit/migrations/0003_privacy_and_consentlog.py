from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
        ("auth_kit", "0002_userprofile_avatar"),
    ]

    operations = [
        migrations.AddField(
            model_name="userprofile",
            name="privacy_configured_at",
            field=models.DateTimeField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="privacy_contact_visibility",
            field=models.CharField(
                choices=[
                    ("none", "Niemand (nur Vorstand / Verwaltung)"),
                    ("internal", "Nur angemeldete Mitglieder (Standard)"),
                    ("public", "Öffentlich (z. B. als Ansprechpartner / Dozent)"),
                ],
                default="internal",
                max_length=16,
            ),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="privacy_newsletter",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="privacy_public_artworks",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="privacy_public_photos",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="privacy_public_profile",
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name="userprofile",
            name="privacy_show_online",
            field=models.BooleanField(default=False),
        ),
        migrations.CreateModel(
            name="ConsentLog",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("consent_key", models.CharField(db_index=True, max_length=64)),
                ("granted", models.BooleanField()),
                ("value_label", models.CharField(blank=True, default="", max_length=64)),
                ("policy_version", models.CharField(default="2026-12", max_length=24)),
                ("text_snapshot", models.TextField(blank=True, default="")),
                (
                    "source",
                    models.CharField(
                        choices=[
                            ("profile", "Profil-Einstellungen"),
                            ("registration", "Registrierung"),
                            ("opt_out_link", "1-Klick Abmeldelink"),
                            ("admin", "Verwaltung"),
                        ],
                        default="profile",
                        max_length=24,
                    ),
                ),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                (
                    "user",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="consent_logs",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at", "-id"],
            },
        ),
    ]
