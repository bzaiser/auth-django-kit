from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.utils.translation import gettext_lazy as _

from .models import UserProfile


class UserRegistrationForm(forms.Form):
    username = forms.CharField(
        label=_("Benutzername"),
        max_length=150,
        help_text=_("Buchstaben, Ziffern sowie @/./+/-/_."),
    )
    email = forms.EmailField(label=_("E-Mail-Adresse"))
    first_name = forms.CharField(label=_("Vorname"), max_length=150, required=False)
    last_name = forms.CharField(label=_("Nachname"), max_length=150, required=False)
    password1 = forms.CharField(label=_("Passwort"), widget=forms.PasswordInput)
    password2 = forms.CharField(label=_("Passwort bestätigen"), widget=forms.PasswordInput)
    privacy_acknowledge = forms.BooleanField(
        label=_("Ich habe die Datenschutzerklärung zur Kenntnis genommen und willige in die Verarbeitung meiner Kontodaten ein."),
        required=True,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault("class", "form-check-input")
            else:
                field.widget.attrs.setdefault("class", "form-control")

    def clean_username(self):
        username = (self.cleaned_data.get("username") or "").strip()
        User = get_user_model()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError(_("Dieser Benutzername ist bereits vergeben."))
        return username

    def clean_email(self):
        email = (self.cleaned_data.get("email") or "").strip().lower()
        User = get_user_model()
        if email and User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError(_("Für diese E-Mail-Adresse existiert bereits ein Konto."))
        return email

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get("password1") or ""
        p2 = cleaned.get("password2") or ""
        if p1 and p2 and p1 != p2:
            self.add_error("password2", _("Die beiden Passwörter stimmen nicht überein."))
        elif p1:
            try:
                validate_password(p1)
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        return cleaned

    def save(self):
        User = get_user_model()
        return User.objects.create_user(
            username=self.cleaned_data["username"],
            email=self.cleaned_data["email"],
            password=self.cleaned_data["password1"],
            first_name=(self.cleaned_data.get("first_name") or "").strip(),
            last_name=(self.cleaned_data.get("last_name") or "").strip(),
        )


class UserProfileForm(forms.ModelForm):
    email = forms.EmailField(label=_("E-Mail"), required=False)
    first_name = forms.CharField(label=_("Vorname"), max_length=150, required=False)
    last_name = forms.CharField(label=_("Nachname"), max_length=150, required=False)

    class Meta:
        model = UserProfile
        fields = [
            "display_name",
            "phone",
            "timezone",
            "language",
            "avatar",
            "avatar_color",
            "bio",
            "notify_email",
        ]
        widgets = {
            "avatar": forms.ClearableFileInput(attrs={"accept": "image/*", "class": "form-control form-control-sm", "data-ds-crop": "profile:square"}),
            "avatar_color": forms.TextInput(attrs={"type": "color", "class": "form-control form-control-color"}),
            "bio": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        if user is not None:
            self.fields["email"].initial = user.email
            self.fields["first_name"].initial = user.first_name
            self.fields["last_name"].initial = user.last_name
        for name, field in self.fields.items():
            if isinstance(field.widget, forms.CheckboxInput):
                field.widget.attrs.setdefault("class", "form-check-input")
            elif name != "avatar_color":
                field.widget.attrs.setdefault("class", "form-control")

    def save(self, commit=True):
        profile = super().save(commit=False)
        if self.user is not None and commit:
            self.user.email = self.cleaned_data.get("email", "")
            self.user.first_name = self.cleaned_data.get("first_name", "")
            self.user.last_name = self.cleaned_data.get("last_name", "")
            self.user.save(update_fields=["email", "first_name", "last_name"])
        if commit:
            profile.save()
        return profile
