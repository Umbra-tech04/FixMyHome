from django import forms
from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.forms import AuthenticationForm, SetPasswordForm
from django.contrib.auth.hashers import make_password
from django.contrib.auth.password_validation import password_validators_help_text_html, validate_password
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import UploadedFile
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from accounts.backends import company_login_allowed
from accounts.models import Company, MasterProfile, Role, User
from accounts.validators import (
    normalize_name,
    normalize_phone,
    validate_email_address,
    validate_name,
    validate_no_angle_brackets,
    validate_phone,
    validate_serbian_pib,
)
from listings.models import Category

REGISTRATION_ROLES = [(Role.USER.value, Role.USER.label), (Role.MASTER.value, Role.MASTER.label)]
MASTER_ONLY_FIELDS = ("professions", "service_area", "contact")


class AccountRegistrationForm(forms.Form):
    email = forms.EmailField(label=_("E-mail"), max_length=254, validators=[validate_email_address])
    password1 = forms.CharField(label=_("Jelszó"), widget=forms.PasswordInput, help_text=password_validators_help_text_html())
    password2 = forms.CharField(label=_("Jelszó újra"), widget=forms.PasswordInput)
    account_name_field = "name"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs["autocomplete"] = "email"
        self.fields[self.account_name_field].widget.attrs["autocomplete"] = "name"

    def clean_email(self):
        # No "already registered" error here (K3): it would tell anyone which addresses have an account.
        return self.cleaned_data["email"].strip().lower()

    def clean(self):
        cleaned = super().clean()
        password1, password2 = cleaned.get("password1"), cleaned.get("password2")
        if password1 and password2 and password1 != password2:
            self.add_error("password2", _("A két jelszó nem egyezik."))
        elif password1:
            try:
                # Unsaved user, so the similarity check can compare against e-mail, name and phone.
                candidate = User(
                    email=cleaned.get("email", ""), name=cleaned.get(self.account_name_field, ""),
                    phone=cleaned.get("phone", ""),
                )
                validate_password(password1, user=candidate)
            except ValidationError as error:
                self.add_error("password1", error)
        return cleaned

    def save(self) -> tuple[User, bool]:
        """Create the account, or return the existing one for this address: (user, created).

        The caller must answer both cases identically (K3). A parallel registration that wins the race for the
        same address (IntegrityError) takes the existing-account branch too.
        """
        email = self.cleaned_data["email"]
        existing = self._find_existing(email)
        if existing is not None:
            # Hash anyway, so this branch costs about as much time as creating an account.
            make_password(self.cleaned_data["password1"])
            return existing, False
        try:
            return self._create(), True
        except IntegrityError:
            existing = User.objects.filter(email__iexact=email).first()
            if existing is None:
                raise  # not the e-mail race: a real bug, let it surface
            return existing, False

    @staticmethod
    def _find_existing(email: str) -> User | None:
        return User.objects.filter(email__iexact=email).first()


class RegistrationForm(AccountRegistrationForm):
    field_order = ("name", "email", "phone", "password1", "password2", "role", *MASTER_ONLY_FIELDS)

    name = forms.CharField(label=_("Név"), max_length=150, validators=[validate_name])
    phone = forms.CharField(label=_("Telefon"), max_length=30, validators=[validate_phone])
    # Preselected "user", so the master-only fields stay hidden until "Mester vagyok" is picked; still required.
    role = forms.ChoiceField(label=_("Szerepkör"), choices=REGISTRATION_ROLES, initial=Role.USER.value)
    professions = forms.ModelMultipleChoiceField(
        label=_("Szakmák (csak mestereknek)"), queryset=Category.objects.all(), required=False,
        widget=forms.CheckboxSelectMultiple,
    )
    # TEMPORARY: PR 3b (registration form redesign) replaces the master-only fields; until then only
    # trimming (CharField default), the length limit and the < > ban apply.
    service_area = forms.CharField(
        label=_("Működési terület (csak mestereknek)"), max_length=200, required=False,
        validators=[validate_no_angle_brackets],
    )
    contact = forms.CharField(
        label=_("Elérhetőség (csak mestereknek)"), max_length=200, required=False,
        validators=[validate_no_angle_brackets],
    )

    def __init__(self, *args, invited_email=None, **kwargs):
        super().__init__(*args, **kwargs)
        if invited_email is not None:
            self.initial.update(email=invited_email, role=Role.MASTER)
            self.fields["email"].disabled = True
            self.fields["role"].disabled = True
        for name in MASTER_ONLY_FIELDS:
            self.fields[name].widget.attrs["data-master-only"] = "1"
        self.fields["phone"].widget.attrs.update({"inputmode": "tel", "autocomplete": "tel"})

    def clean_name(self):
        return normalize_name(self.cleaned_data["name"])

    def clean_phone(self):
        return normalize_phone(self.cleaned_data["phone"])

    def clean(self):
        cleaned = super().clean()
        is_master = cleaned.get("role") == Role.MASTER
        for field in MASTER_ONLY_FIELDS:
            if is_master and not cleaned.get(field):
                self.add_error(field, _("Mestereknél ez a mező kötelező."))
            elif cleaned.get("role") == Role.USER and cleaned.get(field):
                self.add_error(field, _("Ez a mező csak mester szerepkörnél adható meg."))
        return cleaned

    @transaction.atomic
    def _create(self) -> User:
        data = self.cleaned_data
        user = User.objects.create_user(
            email=data["email"], password=data["password1"],
            name=data["name"], phone=data["phone"], role=data["role"],
            email_verified=False,  # the model default is True; only self-registration needs confirmation
        )
        if data["role"] == Role.MASTER:
            profile = MasterProfile.objects.create(
                user=user, service_area=data["service_area"], contact=data["contact"],
                is_available=False,  # hidden from the search until the e-mail is verified (accounts.views.verify_email)
            )
            profile.professions.set(data["professions"])
        return user


class CompanyRegistrationForm(AccountRegistrationForm):
    account_name_field = "contact_person"
    field_order = ("company_name", "tax_number", "registered_office", "contact_person", "email", "password1", "password2")

    company_name = forms.CharField(label=_("Cégnév"), max_length=200, validators=[validate_no_angle_brackets])
    tax_number = forms.CharField(
        label=_("Adószám (PIB)"), validators=[validate_serbian_pib],
        help_text=_("Add meg a szerb adószámot 9 számjeggyel."),
        widget=forms.TextInput(attrs={"inputmode": "numeric"}),
    )
    registered_office = forms.CharField(label=_("Székhely"), max_length=250, validators=[validate_no_angle_brackets])
    contact_person = forms.CharField(label=_("Kapcsolattartó"), max_length=150, validators=[validate_name])

    def clean_contact_person(self):
        return normalize_name(self.cleaned_data["contact_person"])

    @transaction.atomic
    def _create(self) -> User:
        data = self.cleaned_data
        user = User.objects.create_user(
            email=data["email"], password=data["password1"], name=data["contact_person"],
            role=Role.COMPANY, email_verified=False,
        )
        Company.objects.create(
            user=user, name=data["company_name"], tax_number=data["tax_number"],
            registered_office=data["registered_office"], contact_person=data["contact_person"],
        )
        return user


class CompanyRejectionForm(forms.Form):
    reason = forms.CharField(
        label=_("Elutasítás indoklása"),
        widget=forms.Textarea(attrs={"rows": 3}),
        error_messages={"required": _("Add meg az elutasítás indoklását.")},
    )


UNVERIFIED_LOGIN_MESSAGE = _(
    "Még nem erősítetted meg az e-mail-címedet. Nyisd meg a levelünkben kapott linket, "
    'vagy <a href="{url}">kérj új levelet</a>.'
)


def ensure_email_verified(user: User, resend_url=None) -> None:
    # Runs only after authenticate() accepted the password, so axes does not count it as a failed attempt,
    # and only someone who knows the password learns that the account exists.
    if not user.email_verified:
        # format_html gives a safe string, so the login templates ({{ error }}) show a real link.
        message = format_html(UNVERIFIED_LOGIN_MESSAGE, url=resend_url or reverse("resend_verification"))
        raise ValidationError(message, code="email_unverified")


def ensure_company_approved(user: User) -> None:
    if not company_login_allowed(user):
        raise ValidationError(_("A cég fiókja jóváhagyás nélkül nem használható."), code="company_not_approved")


class EmailAddressForm(forms.Form):
    """One e-mail field with the account address normalization rule."""

    email = forms.EmailField(label=_("E-mail"), max_length=254)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].widget.attrs["autocomplete"] = "email"

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()


class CompanyInvitationForm(EmailAddressForm):
    email = forms.EmailField(
        label=_("A mester e-mail-címe"), max_length=254, validators=[validate_email_address],
    )


class EmailAuthenticationForm(AuthenticationForm):
    """Site login: an unverified account cannot log in, even with the right password."""

    def __init__(self, *args, resend_url=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.resend_url = resend_url

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        ensure_company_approved(user)
        ensure_email_verified(user, self.resend_url)


class AdminEmailAuthenticationForm(AdminAuthenticationForm):
    """/admin/ login: the staff check first, then the same e-mail check as on the site."""

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        ensure_company_approved(user)
        ensure_email_verified(user)


AVATAR_MAX_SIDE = 512


class AccountProfileForm(forms.ModelForm):
    """US-15: the logged-in user (customer or master) edits their own account data.

    Changing the e-mail address needs the current password: the address is the login name and where a password
    reset goes, so someone at a browser left logged in must not be able to take the account over with it.
    TODO(shortcut): the new address is not verified again by e-mail.
    """

    current_password = forms.CharField(
        label=_("Jelenlegi jelszó"), required=False, strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
        help_text=_("Csak az e-mail-cím módosításához kell."),
    )

    class Meta:
        model = User
        fields = ["name", "phone", "email", "location_text", "latitude", "longitude", "avatar"]
        labels = {
            "name": _("Név"), "phone": _("Telefon"), "email": _("E-mail"), "location_text": _("Cím vagy település"),
            "avatar": _("Profilkép"),
        }
        widgets = {
            "location_text": forms.TextInput(attrs={"list": "cities", "autocomplete": "off",
                                                    "placeholder": _("Pl. Szabadka, Korzó 1.")}),
            "latitude": forms.HiddenInput(), "longitude": forms.HiddenInput(),
            "avatar": forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp,image/gif"}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["name"].widget.attrs["autocomplete"] = "name"
        self.fields["email"].widget.attrs["autocomplete"] = "email"
        self.fields["phone"].widget.attrs.update({"inputmode": "tel", "autocomplete": "tel"})
        self.old_avatar = self.instance.avatar.name if self.instance.avatar else ""

    def clean_name(self):
        return normalize_name(self.cleaned_data["name"])

    def clean_phone(self):
        phone = self.cleaned_data["phone"].strip()
        return normalize_phone(phone) if phone else ""

    def clean_email(self):
        return self.cleaned_data["email"].strip().lower()

    def clean_avatar(self):
        avatar = self.cleaned_data.get("avatar")
        # A new upload only (False = "clear" ticked; the stored file is not shrunk again).
        if isinstance(avatar, UploadedFile):
            from listings.models import shrink_image, validate_image_upload  # not needed at import time
            validate_image_upload(avatar)  # size and type (US-6)
            return shrink_image(avatar, max_side=AVATAR_MAX_SIDE)
        return avatar

    def clean(self):
        cleaned = super().clean()
        if "email" in self.changed_data and "email" not in self.errors:
            password = cleaned.get("current_password")
            if not password:
                self.add_error("current_password", _("Az e-mail-cím módosításához add meg a jelenlegi jelszavad."))
            elif not self.instance.check_password(password):
                self.add_error("current_password", _("A jelszó nem megfelelő."))
        if (cleaned.get("location_text") or "").strip():
            from listings.forms import fill_coords  # avoids a circular import (listings.forms -> accounts.models)
            fill_coords(self, "location_text")
        else:
            cleaned["location_text"], cleaned["latitude"], cleaned["longitude"] = "", None, None
        return cleaned

    def save(self, commit=True):
        user = super().save(commit)
        old = self.old_avatar
        if commit and old and old != (user.avatar.name if user.avatar else ""):
            # The replaced (or cleared) picture's file goes too, after the save is committed.
            storage = user.avatar.storage
            transaction.on_commit(lambda: storage.delete(old))
        return user


class NewPasswordForm(SetPasswordForm):
    """The password reset's new password: Django's form, which runs AUTH_PASSWORD_VALIDATORS against the
    real account (so it cannot resemble its e-mail, name or phone), with the registration's wording.
    """

    error_messages = {**SetPasswordForm.error_messages, "password_mismatch": _("A két jelszó nem egyezik.")}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["new_password1"].label = _("Új jelszó")
        self.fields["new_password2"].label = _("Új jelszó újra")
