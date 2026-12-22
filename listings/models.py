from datetime import timedelta
from functools import reduce
from io import BytesIO
from operator import or_
from pathlib import Path

from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.base import ContentFile
from django.core.validators import MaxLengthValidator, MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import F, Q
from django.db.models.functions import Length
from django.db.models.lookups import LessThanOrEqual
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone
from django.utils.translation import gettext, gettext_noop
from django.utils.translation import gettext_lazy as _
from PIL import Image, ImageOps

from config.db_constraints import coordinate_constraints, not_empty, one_of
from listings.pricing import MAX_PRICE, PriceUnit


class Category(models.Model):
    name = models.CharField(_("név"), max_length=80, unique=True)

    class Meta:
        ordering = ["name"]
        constraints = [not_empty("name", "listings_category_name_not_empty", _("A név nem lehet üres."))]
        verbose_name = _("kategória")
        verbose_name_plural = _("kategóriák")

    def __str__(self):
        return gettext(self.name)


# A seedelt szakmák (0002_seed_categories) nevei a makemessages-nek: a Category.__str__ fordítja őket.
# TODO(shortcut): csak ezek a nevek fordulnak, az adminban felvett új kategória nem; ha a kategóriák szerkeszthetők
# lesznek, kell egy name_sr mező vagy fordítási tábla.
CATEGORY_NAMES = (
    gettext_noop("Vízszerelő"),
    gettext_noop("Villanyszerelő"),
    gettext_noop("Festő"),
    gettext_noop("Hegesztő"),
    gettext_noop("Asztalos"),
    gettext_noop("Kőműves"),
    gettext_noop("Fűtésszerelő"),
    gettext_noop("Burkoló"),
    gettext_noop("Lakatos"),
    gettext_noop("Tetőfedő"),
)


# Module level, so Meta.constraints can see it (a nested Meta does not see the class body); use it as Ad.Status.
class AdStatus(models.TextChoices):
    OPEN = "open", _("Nyitott")
    IN_PROGRESS = "in_progress", _("Folyamatban")
    DONE = "done", _("Lezárva")
    WITHDRAWN = "withdrawn", _("Visszavonva")


class Ad(models.Model):
    Status = AdStatus

    # Az összes állapotszabály itt van: csak előre lehet lépni, a lezárt/visszavont végállapot.
    TRANSITIONS = {
        Status.OPEN: {Status.IN_PROGRESS, Status.WITHDRAWN},
        Status.IN_PROGRESS: {Status.DONE},
    }
    BADGE_CLASSES = {
        Status.OPEN: "badge-open",
        Status.IN_PROGRESS: "badge-progress",
        Status.DONE: "badge-closed",
        Status.WITHDRAWN: "badge-withdrawn",
    }

    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="ads")
    title = models.CharField(_("cím"), max_length=150)
    description = models.TextField(_("leírás"))
    category = models.ForeignKey(Category, on_delete=models.PROTECT, verbose_name=_("kategória"))
    location_text = models.CharField(_("helyszín"), max_length=200)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    status = models.CharField(_("állapot"), max_length=20, choices=Status.choices, default=Status.OPEN)
    chosen_master = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="chosen_ads",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        # Deliberately no rule tying status to chosen_master (e.g. "in progress needs a master"), and on_delete
        # stays as is: deleting a master's account empties chosen_master (SET_NULL). Role and deletion rules
        # are a team decision (PR 5).
        constraints = [
            *coordinate_constraints("listings_ad"),
            one_of("status", AdStatus, "listings_ad_status_valid", _("Érvénytelen állapot.")),
            models.CheckConstraint(
                condition=Q(chosen_master__isnull=True) | ~Q(owner=F("chosen_master")),
                name="listings_ad_owner_not_chosen_master",
                violation_error_message=_("A hirdetés gazdája nem lehet a kiválasztott mester."),
            ),
            not_empty("title", "listings_ad_title_not_empty", _("A cím nem lehet üres.")),
        ]
        indexes = [
            # listings.geo.nearby_open_ads (the master's home page): status='open' AND category_id=?. The FK index
            # on category alone also walks the category's done and withdrawn ads, which only grow.
            models.Index(fields=["category", "status"], name="ad_category_status_idx"),
        ]
        verbose_name = _("hirdetés")
        verbose_name_plural = _("hirdetések")

    def __str__(self):
        return self.title

    def can_transition_to(self, status):
        return status in self.TRANSITIONS.get(self.status, ())

    def transition_to(self, status):
        if not self.can_transition_to(status):
            target = dict(self.Status.choices).get(status, status)
            raise ValidationError(_("Ez az állapotváltás nem lehetséges: %(current)s → %(target)s.")
                                  % {"current": self.get_status_display(), "target": target})
        self.status = status

    def _lock_and_refresh_status(self):
        """Inside a transaction: lock the row and take the status from the database, so a change another request
        committed after this ad was read (withdrawn, closed) is seen instead of overwritten. (SQLite has no row
        locks; there the re-read narrows the window, PostgreSQL closes it.)"""
        self.status = Ad.objects.select_for_update().values_list("status", flat=True).get(pk=self.pk)

    def choose(self, master):
        # One transaction: an ad "in progress" always has its Job (a second Job for the ad is refused by the
        # OneToOneField, and then the status change is rolled back too).
        with transaction.atomic():
            self._lock_and_refresh_status()
            self.transition_to(self.Status.IN_PROGRESS)
            self.chosen_master = master
            self.save(update_fields=["status", "chosen_master"])
            Job.objects.create(ad=self, master=master)

    def close(self):
        """The owner closes an ad that has no open Job (e.g. the master's account was deleted). An ad with a Job is
        closed by the two-sided confirmation instead (Job.confirm): the owner alone cannot close it."""
        with transaction.atomic():
            self._lock_and_refresh_status()
            self.transition_to(self.Status.DONE)
            # Locked, so a master starting or confirming the job at the same moment waits for this.
            job = Job.objects.select_for_update().filter(ad=self).first()
            if job and job.status == Job.Status.DISPUTED:
                raise ValidationError(_("A munka vitatott: amíg az ügyfélszolgálat nem dönt, nem zárható le."))
            if job and job.status != Job.Status.DONE:
                raise ValidationError(_("A munkát a mesternek és neked is igazolnod kell a „Kész” gombbal."))
            self.save(update_fields=["status"])

    @property
    def accepts_applications(self):
        return self.status == self.Status.OPEN

    @property
    def is_editable(self):
        return self.status in (self.Status.OPEN, self.Status.IN_PROGRESS)

    @property
    def badge_class(self):
        return self.BADGE_CLASSES[self.status]


# Module level for the same reason as AdStatus; use it as Job.Status.
class JobStatus(models.TextChoices):
    ASSIGNED = "assigned", _("Elvállalva")
    IN_PROGRESS = "in_progress", _("Folyamatban")
    DONE = "done", _("Lezárva")
    DISPUTED = "disputed", _("Vitatott")


class Job(models.Model):
    """The work for an ad, created when the owner chooses a master. Its own table, because the schedule and the
    two-sided confirmation (sprint 3) hang on it."""

    Status = JobStatus

    # Only forward, one step at a time; done is final. A disputed job leaves only by the support's decision
    # (tickets): closed, or sent back to the master.
    TRANSITIONS = {
        Status.ASSIGNED: {Status.IN_PROGRESS, Status.DISPUTED},
        Status.IN_PROGRESS: {Status.DONE, Status.DISPUTED},
        Status.DISPUTED: {Status.DONE, Status.IN_PROGRESS},
    }
    BADGE_CLASSES = {
        Status.ASSIGNED: "badge-accepted",
        Status.IN_PROGRESS: "badge-progress",
        Status.DONE: "badge-closed",
        Status.DISPUTED: "badge-disputed",
    }

    # CASCADE for both is provisional: deletion rules are an open team decision (see the README).
    ad = models.OneToOneField(Ad, on_delete=models.CASCADE, related_name="job", verbose_name=_("hirdetés"))
    master = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="jobs",
                               verbose_name=_("mester"))
    status = models.CharField(_("állapot"), max_length=20, choices=Status.choices, default=Status.ASSIGNED)
    scheduled_at = models.DateTimeField(_("időpont"), null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField(_("lezárva"), null=True, blank=True)
    # Who has already confirmed that the work is done (the two-sided confirmation builds on these).
    customer_confirmed_at = models.DateTimeField(null=True, blank=True)
    master_confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            one_of("status", JobStatus, "listings_job_status_valid", _("Érvénytelen állapot.")),
            # Deliberately one-way: a done job may have no closed_at (jobs migrated from old ads have none).
            models.CheckConstraint(
                condition=Q(closed_at__isnull=True) | Q(status=JobStatus.DONE),
                name="listings_job_closed_at_only_when_done",
                violation_error_message=_("Csak lezárt munkának lehet lezárási ideje."),
            ),
        ]
        verbose_name = _("munka")
        verbose_name_plural = _("munkák")

    def __str__(self):
        return f"{self.master} → {self.ad}"

    def can_transition_to(self, status):
        return status in self.TRANSITIONS.get(self.status, ())

    def _refuse(self, status):
        target = dict(self.Status.choices).get(status, status)
        raise ValidationError(_("Ez az állapotváltás nem lehetséges: %(current)s → %(target)s.")
                              % {"current": self.get_status_display(), "target": target})

    def transition_to(self, status):
        if not self.can_transition_to(status):
            self._refuse(status)
        self.status = status

    def start(self):
        if self.status == self.Status.DISPUTED:
            self._refuse(self.Status.IN_PROGRESS)  # a disputed job goes back only by the support's decision
        self.transition_to(self.Status.IN_PROGRESS)
        self.save(update_fields=["status"])

    def dispute(self):
        self.transition_to(self.Status.DISPUTED)
        self.save(update_fields=["status"])

    @property
    def can_complain(self):
        return self.can_transition_to(self.Status.DISPUTED)

    # The results of confirm().
    CONFIRMED = "confirmed"  # this side's confirmation is saved, the other side's is still missing
    CLOSED = "closed"  # this was the second confirmation: the job (and its ad) is done now
    ALREADY = "already"  # nothing changed: this side had already confirmed (a double click)

    def confirm(self, user):
        """`user` (the job's master or the ad's owner) confirms that the work is done. Either side may go first;
        the job is done only when both have confirmed: then it becomes DONE with closed_at, and its ad is closed in
        the same transaction. Returns CONFIRMED, CLOSED or ALREADY; a second click changes nothing and is no error.

        This is the only place a job becomes DONE through the site, and the conditional update below lets exactly
        one request do it: anything that must happen once when the work is done (e.g. payment, #94) hangs on the
        CLOSED result.
        """
        if user.pk == self.master_id:
            field = "master_confirmed_at"
        elif user.pk == self.ad.owner_id:
            field = "customer_confirmed_at"
        else:
            raise PermissionDenied
        with transaction.atomic():
            # The ad first, then the job: the same order as Ad.close, so the two cannot deadlock.
            Ad.objects.select_for_update().values_list("pk", flat=True).get(pk=self.ad_id)
            self.refresh_from_db(fields=["status", "customer_confirmed_at", "master_confirmed_at", "closed_at"],
                                 from_queryset=Job.objects.select_for_update())
            if getattr(self, field) is not None:
                return self.ALREADY
            if self.status == self.Status.DISPUTED:
                raise ValidationError(_("A munka vitatott: amíg az ügyfélszolgálat nem dönt, nem zárható le."))
            if self.status not in self.ACTIVE_STATUSES:
                raise ValidationError(_("Ez a munka már nem igazolható."))
            if field == "master_confirmed_at":
                if self.status != self.Status.IN_PROGRESS:
                    raise ValidationError(_("Előbb kezdd meg a munkát."))
                if not self.has_completion_photos:
                    raise ValidationError(_("Mielőtt igazolod, tölts fel legalább egy fotót a kész munkáról."))
            now = timezone.now()
            # Conditional: if a parallel click got here first (SQLite has no row locks), this one changes nothing.
            if not Job.objects.filter(pk=self.pk, **{f"{field}__isnull": True}).update(**{field: now}):
                self.refresh_from_db(fields=[field])
                return self.ALREADY
            setattr(self, field, now)
            closed = Job.objects.filter(
                pk=self.pk, status=self.Status.IN_PROGRESS,
                customer_confirmed_at__isnull=False, master_confirmed_at__isnull=False,
            ).update(status=self.Status.DONE, closed_at=now)
            if not closed:
                return self.CONFIRMED
            self.status, self.closed_at = self.Status.DONE, now
            Ad.objects.filter(pk=self.ad_id, status=Ad.Status.IN_PROGRESS).update(status=Ad.Status.DONE)
            return self.CLOSED

    @property
    def can_confirm(self):
        """The job can still be confirmed (by the side that has not done it yet)."""
        return self.status in self.ACTIVE_STATUSES

    def close_by_support(self):
        """The support decided a disputed job is fine (tickets.Ticket.decide_dispute): it becomes DONE now, standing in
        for the owner's confirmation (so the owner can rate). The caller holds the row locks and closes the ad."""
        self.transition_to(self.Status.DONE)
        self.closed_at = timezone.now()
        self.customer_confirmed_at = self.customer_confirmed_at or self.closed_at
        self.save(update_fields=["status", "closed_at", "customer_confirmed_at"])

    def return_to_master(self):
        """The support sent a disputed job back for repair: it is IN_PROGRESS again. The confirmations made before the
        complaint no longer count, both sides confirm the repaired work again. The caller holds the row locks."""
        self.transition_to(self.Status.IN_PROGRESS)
        self.customer_confirmed_at = self.master_confirmed_at = None
        self.save(update_fields=["status", "customer_confirmed_at", "master_confirmed_at"])

    @property
    def confirmation_label(self):
        """Where the two-sided confirmation stands, for the badges: None while nobody has confirmed."""
        if self.status == self.Status.DONE:
            return self.Status.DONE.label
        if self.master_confirmed_at:
            return _("Mester igazolta")
        if self.customer_confirmed_at:
            return _("Felhasználó igazolta")
        return None

    # The jobs that are still to be done: the master can (re)schedule them, and they book their hour.
    ACTIVE_STATUSES = (Status.ASSIGNED, Status.IN_PROGRESS)

    @property
    def can_schedule(self):
        """The master can set or change the time until the work is done."""
        return self.status in self.ACTIVE_STATUSES

    @property
    def can_upload_photos(self):
        """The master photographs the finished work while the job is in progress. Not after it is done (the
        photos are the evidence the confirmation builds on) and not while it is disputed."""
        return self.status == self.Status.IN_PROGRESS

    @property
    def has_completion_photos(self):
        """At least one photo of the finished work is required: the two-sided confirmation checks this."""
        return self.photos.exists()

    @property
    def badge_class(self):
        return self.BADGE_CLASSES[self.status]


class Rating(models.Model):
    """One rating per job, written by the ad's owner about the job's master (`job.master`). The rules live here and in
    `listings.ratings` (can_rate), not in a form."""

    MIN_STARS, MAX_STARS = 1, 5
    COMMENT_MAX = 500
    EDIT_WINDOW = timedelta(hours=48)

    job = models.OneToOneField(Job, on_delete=models.CASCADE, related_name="rating", verbose_name=_("munka"))
    # Null only for rows that predate the column (0016 fills them from the ad's owner) or after the account is deleted.
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="ratings_written",
        verbose_name=_("értékelő"),
    )
    stars = models.PositiveSmallIntegerField(
        _("csillag"), validators=[MinValueValidator(MIN_STARS), MaxValueValidator(MAX_STARS)],
    )
    comment = models.TextField(_("vélemény"), blank=True, validators=[MaxLengthValidator(COMMENT_MAX)])
    created_at = models.DateTimeField(_("mikor"), auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.CheckConstraint(
                condition=Q(stars__gte=1, stars__lte=5), name="listings_rating_stars_range",
                violation_error_message=_("Az értékelés 1 és 5 csillag között lehet."),
            ),
            models.CheckConstraint(
                condition=LessThanOrEqual(Length("comment"), 500), name="listings_rating_comment_max_length",
                violation_error_message=_("A vélemény legfeljebb 500 karakter lehet."),
            ),
        ]
        verbose_name = _("értékelés")
        verbose_name_plural = _("értékelések")

    def __str__(self):
        return f"{self.job}: {self.stars}★"

    def clean(self):
        super().clean()
        if not self.job_id:
            return
        if self.job.status != Job.Status.DONE:
            raise ValidationError(_("Csak lezárt munkát lehet értékelni."))
        if self.author_id != self.job.ad.owner_id:
            raise ValidationError(_("Csak a hirdetés gazdája értékelheti a munkát."))

    def is_editable(self, now=None):
        return (now or timezone.now()) < self.editable_until

    @property
    def editable_until(self):
        return self.created_at + self.EDIT_WINDOW


IMAGE_MAX_SIDE = 1600
IMAGE_QUALITY = 82
# A tiny PNG can claim 12000×12000 px and take hundreds of MB to decode. Pillow refuses to open an image over twice
# this many pixels (DecompressionBombError), and Django's ImageField turns that into an "invalid image" form error.
Image.MAX_IMAGE_PIXELS = 40_000_000


def shrink_image(file, max_side=IMAGE_MAX_SIDE):
    """JPEG, a hosszabb oldal legfeljebb max_side, az EXIF szerint elforgatva; az átlátszó rész fehér."""
    with Image.open(file) as source:
        source.draft("RGB", (max_side, max_side))  # a JPEG is decoded at a reduced scale already
        image = ImageOps.exif_transpose(source)
        image.thumbnail((max_side, max_side))
        if image.mode != "RGB":
            # Az átlátszó PNG sima RGB-re alakítva fekete lenne: fehér háttérre tesszük.
            rgba = image.convert("RGBA")
            image = Image.new("RGB", rgba.size, "white")
            image.paste(rgba, mask=rgba)
        out = BytesIO()
        image.save(out, "JPEG", quality=IMAGE_QUALITY, optimize=True)
    return ContentFile(out.getvalue(), name=f"{Path(file.name).stem}.jpg")


class AdImage(models.Model):
    ad = models.ForeignKey(Ad, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="ads/")

    class Meta:
        verbose_name = _("hirdetéskép")
        verbose_name_plural = _("hirdetésképek")
        # Feltöltési sorrend: a galéria és a jelentés űrlap „1. kép, 2. kép…” számozása így mindig ugyanaz.
        ordering = ["pk"]

    def save(self, *args, **kwargs):
        # Csak az új feltöltést (a már tárolt kép nem változik): a nagy kép lassan tölt be.
        if self.image and not self.image._committed:
            self.image = shrink_image(self.image)
        super().save(*args, **kwargs)


@receiver(post_delete, sender=AdImage)
def delete_image_file(sender, instance, **kwargs):
    # A törölt (pl. sértő) kép a régi URL-jén se legyen elérhető; csak sikeres törlés után.
    transaction.on_commit(lambda: instance.image.delete(save=False))


# --- Profilkép és referenciaképek feltöltése (US-6) --------------------------------------------------------------

MAX_UPLOAD_MB = 5
UPLOAD_EXTENSIONS = ("jpg", "jpeg", "png", "webp", "gif")


def validate_image_upload(file):
    """A profilkép és a referenciakép: legfeljebb MAX_UPLOAD_MB, és csak a megszokott képtípusok.

    (Hogy valóban kép-e, azt az ImageField nézi meg; a túl sok képpontú képet a Pillow-korlát.)"""
    if file.size > MAX_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(_("A kép legfeljebb %(mb)d MB lehet.") % {"mb": MAX_UPLOAD_MB}, code="file_too_large")
    if Path(file.name).suffix.lower().lstrip(".") not in UPLOAD_EXTENSIONS:
        raise ValidationError(_("Csak JPG, PNG, WebP vagy GIF képet tölthetsz fel."), code="invalid_extension")


class ReferenceImage(models.Model):
    """A mester korábbi munkájáról készült kép, rövid leírással: akkor is látszik, ha az appban még nincs lezárt
    munkája."""

    MAX_COUNT = 12

    master = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reference_images",
                               verbose_name=_("mester"))
    image = models.ImageField(_("kép"), upload_to="references/", validators=[validate_image_upload])
    caption = models.CharField(_("leírás"), max_length=150)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]  # a legújabb elöl
        constraints = [not_empty("caption", "listings_referenceimage_caption_not_empty",
                                 _("A leírás nem lehet üres."))]
        verbose_name = _("referenciakép")
        verbose_name_plural = _("referenciaképek")

    def __str__(self):
        return self.caption

    def save(self, *args, **kwargs):
        if self.image and not self.image._committed:  # csak az új feltöltést kicsinyítjük
            self.image = shrink_image(self.image)
        super().save(*args, **kwargs)


@receiver(post_delete, sender=ReferenceImage)
def delete_reference_file(sender, instance, **kwargs):
    transaction.on_commit(lambda: instance.image.delete(save=False))


# --- A kész munka fotói (US-4) ----------------------------------------------------------------------------------

class JobPhoto(models.Model):
    """A mester fotója a kész munkáról: bizonyíték a hirdetőnek, és a mester adatlapján a Korábbi munkák között is
    látszik. Csak folyamatban lévő munkához tölthető fel (Job.can_upload_photos)."""

    MAX_COUNT = 10

    job = models.ForeignKey(Job, on_delete=models.CASCADE, related_name="photos", verbose_name=_("munka"))
    image = models.ImageField(_("kép"), upload_to="jobs/", validators=[validate_image_upload])
    created_at = models.DateTimeField(_("feltöltve"), auto_now_add=True)

    class Meta:
        ordering = ["pk"]  # feltöltési sorrend
        verbose_name = _("munkafotó")
        verbose_name_plural = _("munkafotók")

    def __str__(self):
        return f"{self.job} – {self.image.name}"

    def save(self, *args, **kwargs):
        if self.image and not self.image._committed:  # csak az új feltöltést kicsinyítjük
            self.image = shrink_image(self.image)
        super().save(*args, **kwargs)


@receiver(post_delete, sender=JobPhoto)
def delete_job_photo_file(sender, instance, **kwargs):
    transaction.on_commit(lambda: instance.image.delete(save=False))


# Module level for the same reason as AdStatus; use it as Application.Inspection.
class InspectionStatus(models.TextChoices):
    PROPOSED = "proposed", _("Javasolva")
    ACCEPTED = "accepted", _("Elfogadva")
    REJECTED = "rejected", _("Elutasítva")


class Application(models.Model):
    Inspection = InspectionStatus
    INSPECTION_BADGES = {
        Inspection.PROPOSED: "badge-pending",
        Inspection.ACCEPTED: "badge-accepted",
        Inspection.REJECTED: "badge-rejected",
    }

    ad = models.ForeignKey(Ad, on_delete=models.CASCADE, related_name="applications")
    master = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="applications")
    message = models.TextField(_("üzenet"), blank=True)
    # A mester jelentkezéskor kérhet még képet; a hirdető a hirdetés oldalán tölthet fel hozzá.
    wants_more_images = models.BooleanField(_("több képet kér"), default=False)
    # Helyszíni megtekintés: a mester javasol egy időpontot, a hirdető elfogadja vagy elutasítja.
    # Üres állapot = nincs javaslat (ilyenkor az időpont is üres).
    inspection_at = models.DateTimeField(_("megtekintés időpontja"), null=True, blank=True)
    inspection_status = models.CharField(_("megtekintés állapota"), max_length=20, choices=Inspection.choices,
                                         blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["ad", "master"], name="unique_application_per_ad_and_master"),
            models.CheckConstraint(
                condition=Q(inspection_status__in=["", *InspectionStatus.values]),
                name="listings_application_inspection_status_valid",
                violation_error_message=_("Érvénytelen megtekintési állapot."),
            ),
            # Javaslat időpont nélkül (vagy időpont javaslat nélkül) nem létezhet.
            models.CheckConstraint(
                condition=Q(inspection_status="", inspection_at__isnull=True)
                | (~Q(inspection_status="") & Q(inspection_at__isnull=False)),
                name="listings_application_inspection_at_with_status",
                violation_error_message=_("A megtekintés időpontja és állapota csak együtt adható meg."),
            ),
        ]
        verbose_name = _("jelentkezés")
        verbose_name_plural = _("jelentkezések")

    def __str__(self):
        return f"{self.master} → {self.ad}"

    # --- Helyszíni megtekintés (az összes szabály itt van, a nézetek csak hívják) ---

    def propose_inspection(self, at):
        """A mester új időpontot javasol; egy elutasított vagy még meg nem válaszolt javaslatot lecserél."""
        if self.inspection_status == self.Inspection.ACCEPTED:
            raise ValidationError(_("A hirdető már elfogadta a megtekintés időpontját."))
        self.inspection_at, self.inspection_status = at, self.Inspection.PROPOSED

    def answer_inspection(self, accept):
        """A hirdető elfogadja vagy elutasítja a javasolt időpontot."""
        if self.inspection_status != self.Inspection.PROPOSED:
            raise ValidationError(_("Nincs válaszra váró megtekintési időpont."))
        if accept and self.inspection_at < timezone.now():
            raise ValidationError(_("Ez az időpont már elmúlt. Várd meg, amíg a mester új időpontot javasol."))
        self.inspection_status = self.Inspection.ACCEPTED if accept else self.Inspection.REJECTED

    @property
    def can_propose_inspection(self):
        return self.ad.accepts_applications and self.inspection_status != self.Inspection.ACCEPTED

    @property
    def awaits_inspection_answer(self):
        return self.ad.accepts_applications and self.inspection_status == self.Inspection.PROPOSED

    @property
    def inspection_badge_class(self):
        return self.INSPECTION_BADGES.get(self.inspection_status, "")

    # Az állapot nincs tárolva: az ad.chosen_master-ből következik.
    STATUS_LABELS = {"pending": _("Függőben"), "accepted": _("Elfogadva"), "rejected": _("Elutasítva")}
    STATUS_BADGES = {"pending": "badge-pending", "accepted": "badge-accepted", "rejected": "badge-rejected"}

    @property
    def status(self):
        chosen = self.ad.chosen_master_id
        if chosen is None:
            return "pending" if self.ad.status == Ad.Status.OPEN else "rejected"
        return "accepted" if chosen == self.master_id else "rejected"

    @property
    def status_label(self):
        return self.STATUS_LABELS[self.status]

    @property
    def badge_class(self):
        return self.STATUS_BADGES[self.status]


# The old coarse price, kept only so that existing rows survive (see ServiceListing.price_category).
# Module level for the same reason as AdStatus; use it as ServiceListing.PriceCategory.
class PriceCategory(models.TextChoices):
    LOW = "low", _("Olcsó")
    MEDIUM = "medium", _("Közepes")
    HIGH = "high", _("Drága")


class ServiceListing(models.Model):
    PriceCategory = PriceCategory
    PriceUnit = PriceUnit

    master = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="services")
    title = models.CharField(_("megnevezés"), max_length=150)
    description = models.TextField(_("leírás"))
    category = models.ForeignKey(Category, on_delete=models.PROTECT, verbose_name=_("kategória"))
    service_area = models.CharField(_("működési terület"), max_length=200)
    # LEGACY: the price category the services had before the exact price. Not shown and not editable any more;
    # new rows leave it empty. The column stays so no existing service is lost; dropping it is a later team decision.
    price_category = models.CharField(_("árkategória (régi)"), max_length=10, choices=PriceCategory.choices,
                                      null=True, blank=True)
    # The exact price. Empty only on the old rows (the form asks for all of it): they show "Ár egyeztetés alapján".
    price_amount = models.PositiveIntegerField(_("ár (din)"), null=True, blank=True)
    price_unit = models.CharField(_("egység"), max_length=10, choices=PriceUnit.choices, null=True, blank=True)
    price_from = models.BooleanField(_("kiinduló ár („-tól”)"), default=False)
    is_active = models.BooleanField(_("aktív"), default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # Every rule on the price columns lets NULL through (the old rows have no price).
            one_of("price_category", PriceCategory, "listings_servicelisting_price_category_valid",
                   _("Érvénytelen árkategória."), nullable=True),
            one_of("price_unit", PriceUnit, "listings_servicelisting_price_unit_valid", _("Érvénytelen egység."),
                   nullable=True),
            models.CheckConstraint(
                condition=Q(price_amount__isnull=True) | Q(price_amount__gte=1, price_amount__lte=MAX_PRICE),
                name="listings_servicelisting_price_amount_range",
                violation_error_message=_("Az árnak 1 és %(max)s din között kell lennie.") % {"max": f"{MAX_PRICE:,}".replace(",", " ")},
            ),
            models.CheckConstraint(
                condition=Q(price_amount__isnull=True, price_unit__isnull=True)
                | Q(price_amount__isnull=False, price_unit__isnull=False),
                name="listings_servicelisting_price_amount_with_unit",
                violation_error_message=_("Az összeget és az egységet együtt kell megadni (vagy egyiket sem)."),
            ),
            not_empty("title", "listings_servicelisting_title_not_empty", _("A megnevezés nem lehet üres.")),
        ]
        verbose_name = _("szolgáltatás-hirdetés")
        verbose_name_plural = _("szolgáltatás-hirdetések")

    def __str__(self):
        return self.title


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise PermissionDenied("A törlési napló nem módosítható.")

    def delete(self):
        raise PermissionDenied("A törlési napló nem törölhető.")


class DeletionLog(models.Model):
    """Egy törlés nyoma. Csak új sor vehető fel; a meglévő nem módosítható és nem törölhető."""

    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name=_("törölte"),
    )
    # Szöveges másolat: a fiók törlése után is látszik, ki törölt.
    deleted_by_label = models.CharField(_("törölte (név, e-mail)"), max_length=420)
    created_at = models.DateTimeField(_("mikor"), auto_now_add=True)
    reason = models.TextField(_("indok"))
    object_type = models.CharField(_("típus"), max_length=80)
    object_id = models.PositiveBigIntegerField(_("azonosító"))
    object_repr = models.TextField(_("törölt tartalom"))

    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [not_empty("reason", "listings_deletionlog_reason_not_empty", _("Az indok nem lehet üres."))]
        verbose_name = _("törlési naplóbejegyzés")
        verbose_name_plural = _("törlési napló")

    def __str__(self):
        return f"{self.object_type} #{self.object_id}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionDenied("A törlési napló nem módosítható.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("A törlési napló nem törölhető.")


class ReportReason(models.TextChoices):
    OFFENSIVE = "offensive", _("Sértő vagy durva tartalom")
    INAPPROPRIATE = "inappropriate", _("Oda nem illő kép vagy szöveg")
    SCAM = "scam", _("Csalás, átverés")
    SPAM = "spam", _("Reklám, kéretlen tartalom")
    OTHER = "other", _("Egyéb")


# The things a Report can point at: exactly one is set (an ad image is reported with its ad set too). US-12: first
# the ads and their images, then the content that came later (ratings, services, profile and reference pictures,
# photos of the finished work).
REPORT_TARGETS = ("ad", "rating", "service", "avatar_user", "reference", "job_photo")


def _only_target(field):
    return Q(**{f"{name}__isnull": name != field for name in REPORT_TARGETS})


class Report(models.Model):
    """Egy tartalom jelentése: hirdetés (image üres), hirdetéskép (ad és image), értékelés, szolgáltatás, profilkép
    (avatar_user: akinek a profilképe), referenciakép vagy a kész munka fotója. Az ügyfélszolgálat listájába kerül."""

    Reason = ReportReason

    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports",
                                 verbose_name=_("jelentette"))
    ad = models.ForeignKey(Ad, null=True, blank=True, on_delete=models.CASCADE, related_name="reports",
                           verbose_name=_("hirdetés"))
    image = models.ForeignKey(AdImage, null=True, blank=True, on_delete=models.CASCADE, related_name="reports",
                              verbose_name=_("kép"))
    rating = models.ForeignKey(Rating, null=True, blank=True, on_delete=models.CASCADE, related_name="reports",
                               verbose_name=_("értékelés"))
    service = models.ForeignKey(ServiceListing, null=True, blank=True, on_delete=models.CASCADE,
                                related_name="reports", verbose_name=_("szolgáltatás"))
    # The profile picture lives on the user (User.avatar), so the report points at its owner.
    avatar_user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.CASCADE,
                                    related_name="avatar_reports", verbose_name=_("profilkép"))
    reference = models.ForeignKey(ReferenceImage, null=True, blank=True, on_delete=models.CASCADE,
                                  related_name="reports", verbose_name=_("referenciakép"))
    job_photo = models.ForeignKey(JobPhoto, null=True, blank=True, on_delete=models.CASCADE, related_name="reports",
                                  verbose_name=_("munkafotó"))
    reason = models.CharField(_("ok"), max_length=20, choices=Reason.choices)
    created_at = models.DateTimeField(_("mikor"), auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            one_of("reason", ReportReason, "listings_report_reason_valid", _("Válassz egy okot a listából.")),
            models.CheckConstraint(
                condition=reduce(or_, (_only_target(field) for field in REPORT_TARGETS))
                & (Q(image__isnull=True) | Q(ad__isnull=False)),
                name="listings_report_one_target",
                violation_error_message=_("A jelentés pontosan egy tartalomra vonatkozhat."),
            ),
            # Ugyanazt csak egyszer: a hirdetést (kép nélkül) és minden képet külön.
            models.UniqueConstraint(fields=["reporter", "ad"], condition=Q(image__isnull=True),
                                    name="listings_report_once_per_ad", violation_error_message=_("Ezt már jelentetted.")),
            models.UniqueConstraint(fields=["reporter", "image"], condition=Q(image__isnull=False),
                                    name="listings_report_once_per_image", violation_error_message=_("Ezt már jelentetted.")),
            *(models.UniqueConstraint(fields=["reporter", field], condition=Q(**{f"{field}__isnull": False}),
                                      name=f"listings_report_once_per_{field}",
                                      violation_error_message=_("Ezt már jelentetted."))
              for field in REPORT_TARGETS[1:]),
        ]
        verbose_name = _("jelentés")
        verbose_name_plural = _("jelentések")

    @property
    def target_field(self):
        """The name of the field the report points at ("image" for an ad image)."""
        if self.image_id:
            return "image"
        return next(field for field in REPORT_TARGETS if getattr(self, f"{field}_id"))

    @property
    def target(self):
        return getattr(self, self.target_field)

    def __str__(self):
        field = self.target_field
        subject = self.ad if field == "image" else self.target  # an ad image has no name of its own
        return f"{subject} – {self._meta.get_field(field).verbose_name}: {self.get_reason_display()}"