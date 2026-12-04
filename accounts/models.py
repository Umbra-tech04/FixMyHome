from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models.functions import Lower
from django.utils import timezone
from django.utils.translation import get_language, gettext_lazy as _

from accounts.validators import (
    normalize_name, normalize_phone, validate_email_address, validate_name, validate_phone, validate_serbian_pib,
)
from config.db_constraints import coordinate_constraints, not_empty, one_of


class Role(models.TextChoices):
    USER = "user", _("Felhasználó")
    MASTER = "master", _("Mester")
    SUPPORT = "support", _("Ügyfélszolgálat")
    COMPANY = "company", _("Cég")


def current_language():
    """The active language of the request (e.g. a registration in Serbian), or the site's default outside one."""
    language = get_language()
    return language if language in dict(settings.LANGUAGES) else settings.LANGUAGE_CODE


class UserManager(BaseUserManager):
    use_in_migrations = True

    def _create_user(self, email, password, **extra_fields):
        if not email:
            raise ValueError("Az e-mail-cím megadása kötelező.")
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_user(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self._create_user(email, password, **extra_fields)

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault("is_staff", True)
        extra_fields.setdefault("is_superuser", True)
        return self._create_user(email, password, **extra_fields)

    def get_by_natural_key(self, email):
        return self.get(email__iexact=email)


class User(AbstractUser):
    username = None
    email = models.EmailField(_("e-mail"), unique=True, validators=[validate_email_address])
    name = models.CharField(_("név"), max_length=150, validators=[validate_name])
    # Új adat E.164 alakban (+381641234567); a régi adatokat nem alakítjuk át, csak a következő mentéskor.
    phone = models.CharField(_("telefon"), max_length=30, blank=True, validators=[validate_phone])
    role = models.CharField(_("szerepkör"), max_length=20, choices=Role.choices, default=Role.USER)
    # True by default: existing rows, seed_demo, the admin and createsuperuser all give verified accounts.
    # Only the public registration form sets it to False explicitly (accounts.forms.RegistrationForm).
    email_verified = models.BooleanField(_("e-mail megerősítve"), default=True)
    # A felhasználó mentett helye (a "Mesterek a közelben" oldal innen tölti vissza belépés után).
    location_text = models.CharField(_("hely"), max_length=200, blank=True)
    latitude = models.FloatField(_("szélesség"), null=True, blank=True)
    longitude = models.FloatField(_("hosszúság"), null=True, blank=True)
    # The language the e-mails others trigger (a moved job, a company decision) are written in: the one the user
    # last used the site in (accounts.middleware.remember_language).
    language = models.CharField(_("nyelv"), max_length=10, choices=settings.LANGUAGES, default=current_language)
    # Profilkép (US-15). A feltöltést a profil űrlap kicsinyíti (accounts.forms.AccountProfileForm).
    avatar = models.ImageField(_("profilkép"), upload_to="avatars/", blank=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["name"]

    objects = UserManager()

    class Meta(AbstractUser.Meta):
        constraints = [
            # save() lowercases, but update(), bulk_create() and raw SQL do not: the database itself refuses
            # "Anna@x.hu" next to "anna@x.hu". unique=True stays (the admin's field error comes from it).
            models.UniqueConstraint(
                Lower("email"), name="accounts_user_email_ci_unique",
                violation_error_message=_("Ezzel az e-mail-címmel már van fiók."),
            ),
            not_empty("email", "accounts_user_email_not_empty", _("Az e-mail-cím nem lehet üres.")),
            one_of("role", Role, "accounts_user_role_valid", _("Érvénytelen szerepkör.")),
            *coordinate_constraints("accounts_user"),
        ]

    def clean(self):
        super().clean()
        self.email = self.email.strip().lower()
        self.name = normalize_name(self.name)
        if self.phone:
            try:
                self.phone = normalize_phone(self.phone)
            except ValidationError:
                pass  # a mezőhibát a validate_phone már jelentette

    def save(self, *args, **kwargs):
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email

    @property
    def avatar_url(self):
        """The profile picture's URL, or "" without one (templates cannot call .url on an empty file)."""
        return self.avatar.url if self.avatar else ""


class CompanyStatus(models.TextChoices):
    PENDING = "pending", _("Jóváhagyásra vár")
    APPROVED = "approved", _("Jóváhagyva")
    REJECTED = "rejected", _("Elutasítva")


class Company(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="company")
    name = models.CharField(_("cégnév"), max_length=200)
    tax_number = models.CharField(_("adószám (PIB)"), max_length=9, validators=[validate_serbian_pib])
    registered_office = models.CharField(_("székhely"), max_length=250)
    contact_person = models.CharField(_("kapcsolattartó"), max_length=150, validators=[validate_name])
    status = models.CharField(_("jóváhagyási állapot"), max_length=20, choices=CompanyStatus, default=CompanyStatus.PENDING)
    rejection_reason = models.TextField(_("elutasítás indoklása"), blank=True)

    class Meta:
        verbose_name = _("cég")
        verbose_name_plural = _("cégek")
        constraints = [
            not_empty("name", "accounts_company_name_not_empty", _("A cégnév nem lehet üres.")),
            not_empty("tax_number", "accounts_company_tax_number_not_empty", _("Az adószám nem lehet üres.")),
            not_empty("registered_office", "accounts_company_office_not_empty", _("A székhely nem lehet üres.")),
            not_empty("contact_person", "accounts_company_contact_not_empty", _("A kapcsolattartó nem lehet üres.")),
            one_of("status", CompanyStatus, "accounts_company_status_valid", _("Érvénytelen jóváhagyási állapot.")),
        ]

    def __str__(self):
        return self.name


class CompanyInvitationStatus(models.TextChoices):
    ACTIVE = "active", _("Aktív")
    EXPIRED = "expired", _("Lejárt")
    REVOKED = "revoked", _("Visszavont")
    ACCEPTED = "accepted", _("Elfogadott")


class CompanyInvitationQuerySet(models.QuerySet):
    def pending(self):
        return self.filter(revoked_at__isnull=True, accepted_at__isnull=True, expired_at__isnull=True)

    def active(self, *, at=None):
        return self.pending().filter(expires_at__gt=at if at is not None else timezone.now())


class CompanyInvitation(models.Model):
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="invitations")
    email = models.EmailField(_("e-mail"), validators=[validate_email_address])
    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    accepted_at = models.DateTimeField(null=True, blank=True)
    # Record expiry when another invitation needs the unique slot for this address.
    expired_at = models.DateTimeField(null=True, blank=True, editable=False)

    objects = CompanyInvitationQuerySet.as_manager()

    class Meta:
        ordering = ("-created_at", "-pk")
        constraints = [
            models.UniqueConstraint(
                fields=("company", "email"),
                condition=models.Q(revoked_at__isnull=True, accepted_at__isnull=True, expired_at__isnull=True),
                name="accounts_company_invitation_pending_unique",
            ),
        ]

    @property
    def status(self):
        if self.accepted_at is not None:
            return CompanyInvitationStatus.ACCEPTED
        if self.revoked_at is not None:
            return CompanyInvitationStatus.REVOKED
        if self.expired_at is not None or self.expires_at <= timezone.now():
            return CompanyInvitationStatus.EXPIRED
        return CompanyInvitationStatus.ACTIVE


class MasterProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="master_profile")
    company = models.ForeignKey(Company, on_delete=models.SET_NULL, related_name="masters", null=True, blank=True)
    # Saját kapcsolótábla, hogy a használt szakma ne legyen törölhető (PROTECT).
    professions = models.ManyToManyField("listings.Category", through="MasterProfession", verbose_name=_("szakmák"))
    service_area = models.CharField(_("működési terület"), max_length=200)
    contact = models.CharField(_("elérhetőség"), max_length=200)
    latitude = models.FloatField(_("szélesség"), null=True, blank=True)
    longitude = models.FloatField(_("hosszúság"), null=True, blank=True)
    is_available = models.BooleanField(_("most elérhető"), default=True)
    # US-15: a mester adatlapján látszanak.
    qualification = models.CharField(_("képzettség"), max_length=200, blank=True)
    bio = models.TextField(_("bemutatkozás"), max_length=1000, blank=True)

    class Meta:
        constraints = coordinate_constraints("accounts_masterprofile")

    def __str__(self):
        return f"{self.user} ({', '.join(map(str, self.professions.all()))})"


class MasterProfession(models.Model):
    profile = models.ForeignKey(MasterProfile, on_delete=models.CASCADE)
    category = models.ForeignKey("listings.Category", on_delete=models.PROTECT, verbose_name=_("szakma"))

    class Meta:
        constraints = [models.UniqueConstraint(fields=["profile", "category"], name="accounts_masterprofession_unique")]
        verbose_name = _("szakma")
        verbose_name_plural = _("szakmák")

    def __str__(self):
        return str(self.category)


def mark_email_verified(user_ids) -> int:
    """Verify these accounts and show their master profiles in the search; returns how many changed.

    Accounts that are already verified are left alone, so a reused link (or a repeated admin action)
    cannot undo a master's later "unavailable" choice.
    """
    with transaction.atomic():
        pending = list(User.objects.filter(pk__in=user_ids, email_verified=False).values_list("pk", flat=True))
        User.objects.filter(pk__in=pending).update(email_verified=True)
        # Unverified masters are hidden from the search (is_available=False since registration).
        MasterProfile.objects.filter(user_id__in=pending).update(is_available=True)
    return len(pending)
