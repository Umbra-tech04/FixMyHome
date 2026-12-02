from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import models, transaction
from django.db.models import F, Q
from django.utils import timezone

from config.db_constraints import coordinate_constraints, not_empty, one_of
from listings.pricing import MAX_PRICE, PriceUnit, format_price


class Category(models.Model):
    name = models.CharField("név", max_length=80, unique=True)

    class Meta:
        ordering = ["name"]
        constraints = [not_empty("name", "listings_category_name_not_empty", "A név nem lehet üres.")]
        verbose_name = "kategória"
        verbose_name_plural = "kategóriák"

    def __str__(self):
        return self.name


# Module level, so Meta.constraints can see it (a nested Meta does not see the class body); use it as Ad.Status.
class AdStatus(models.TextChoices):
    OPEN = "open", "Nyitott"
    IN_PROGRESS = "in_progress", "Folyamatban"
    DONE = "done", "Lezárva"
    WITHDRAWN = "withdrawn", "Visszavonva"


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
    title = models.CharField("cím", max_length=150)
    description = models.TextField("leírás")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, verbose_name="kategória")
    location_text = models.CharField("helyszín", max_length=200)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    status = models.CharField("állapot", max_length=20, choices=Status.choices, default=Status.OPEN)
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
            one_of("status", AdStatus, "listings_ad_status_valid", "Érvénytelen állapot."),
            models.CheckConstraint(
                condition=Q(chosen_master__isnull=True) | ~Q(owner=F("chosen_master")),
                name="listings_ad_owner_not_chosen_master",
                violation_error_message="A hirdetés gazdája nem lehet a kiválasztott mester.",
            ),
            not_empty("title", "listings_ad_title_not_empty", "A cím nem lehet üres."),
        ]
        indexes = [
            # listings.geo.nearby_open_ads (the master's home page): status='open' AND category_id=?. The FK index
            # on category alone also walks the category's done and withdrawn ads, which only grow.
            models.Index(fields=["category", "status"], name="ad_category_status_idx"),
        ]
        verbose_name = "hirdetés"
        verbose_name_plural = "hirdetések"

    def __str__(self):
        return self.title

    def can_transition_to(self, status):
        return status in self.TRANSITIONS.get(self.status, ())

    def transition_to(self, status):
        if not self.can_transition_to(status):
            target = dict(self.Status.choices).get(status, status)
            raise ValidationError(f"Ez az állapotváltás nem lehetséges: {self.get_status_display()} → {target}.")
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
        """The owner closes the ad; its Job (if it has one) is closed in the same transaction."""
        with transaction.atomic():
            self._lock_and_refresh_status()
            self.transition_to(self.Status.DONE)
            self.save(update_fields=["status"])
            # Locked, so a master starting the job at the same moment waits for this and then sees it done.
            job = Job.objects.select_for_update().filter(ad=self).first()
            if job and job.status != Job.Status.DONE:
                job.close()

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
    ASSIGNED = "assigned", "Elvállalva"
    IN_PROGRESS = "in_progress", "Folyamatban"
    DONE = "done", "Lezárva"


class Job(models.Model):
    """The work for an ad, created when the owner chooses a master. Its own table, because the schedule and the
    two-sided confirmation (sprint 3) hang on it."""

    Status = JobStatus

    # Only forward, one step at a time; done is final.
    TRANSITIONS = {
        Status.ASSIGNED: {Status.IN_PROGRESS},
        Status.IN_PROGRESS: {Status.DONE},
    }
    BADGE_CLASSES = {
        Status.ASSIGNED: "badge-accepted",
        Status.IN_PROGRESS: "badge-progress",
        Status.DONE: "badge-closed",
    }

    # CASCADE for both is provisional: deletion rules are an open team decision (see the README).
    ad = models.OneToOneField(Ad, on_delete=models.CASCADE, related_name="job", verbose_name="hirdetés")
    master = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="jobs",
                               verbose_name="mester")
    status = models.CharField("állapot", max_length=20, choices=Status.choices, default=Status.ASSIGNED)
    scheduled_at = models.DateTimeField("időpont", null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    closed_at = models.DateTimeField("lezárva", null=True, blank=True)
    # Who has already confirmed that the work is done (the two-sided confirmation builds on these).
    customer_confirmed_at = models.DateTimeField(null=True, blank=True)
    master_confirmed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            one_of("status", JobStatus, "listings_job_status_valid", "Érvénytelen állapot."),
            # Deliberately one-way: a done job may have no closed_at (jobs migrated from old ads have none).
            models.CheckConstraint(
                condition=Q(closed_at__isnull=True) | Q(status=JobStatus.DONE),
                name="listings_job_closed_at_only_when_done",
                violation_error_message="Csak lezárt munkának lehet lezárási ideje.",
            ),
        ]
        verbose_name = "munka"
        verbose_name_plural = "munkák"

    def __str__(self):
        return f"{self.master} → {self.ad}"

    def can_transition_to(self, status):
        return status in self.TRANSITIONS.get(self.status, ())

    def transition_to(self, status):
        if not self.can_transition_to(status):
            target = dict(self.Status.choices).get(status, status)
            raise ValidationError(f"Ez az állapotváltás nem lehetséges: {self.get_status_display()} → {target}.")
        self.status = status

    def start(self):
        self.transition_to(self.Status.IN_PROGRESS)
        self.save(update_fields=["status"])

    def close(self):
        """The owner confirms the work: closed now, and a job the master has not started yet walks through
        both steps (so the order is kept), saved once."""
        if self.status == self.Status.ASSIGNED:
            self.transition_to(self.Status.IN_PROGRESS)
        self.transition_to(self.Status.DONE)
        self.closed_at = self.customer_confirmed_at = timezone.now()
        self.save(update_fields=["status", "closed_at", "customer_confirmed_at"])

    # The jobs that are still to be done: the master can (re)schedule them, and they book their hour.
    ACTIVE_STATUSES = (Status.ASSIGNED, Status.IN_PROGRESS)

    @property
    def can_schedule(self):
        """The master can set or change the time until the work is done."""
        return self.status in self.ACTIVE_STATUSES

    @property
    def badge_class(self):
        return self.BADGE_CLASSES[self.status]


class AdImage(models.Model):
    ad = models.ForeignKey(Ad, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="ads/")

    class Meta:
        # Feltöltési sorrend: a galéria és a jelentés űrlap „1. kép, 2. kép…” számozása így mindig ugyanaz.
        ordering = ["pk"]


class Application(models.Model):
    ad = models.ForeignKey(Ad, on_delete=models.CASCADE, related_name="applications")
    master = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="applications")
    message = models.TextField("üzenet", blank=True)
    # A mester jelentkezéskor kérhet még képet; a hirdető a hirdetés oldalán tölthet fel hozzá.
    wants_more_images = models.BooleanField("több képet kér", default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["ad", "master"], name="unique_application_per_ad_and_master")]
        verbose_name = "jelentkezés"
        verbose_name_plural = "jelentkezések"

    def __str__(self):
        return f"{self.master} → {self.ad}"

    # Az állapot nincs tárolva: az ad.chosen_master-ből következik.
    STATUS_LABELS = {"pending": "Függőben", "accepted": "Elfogadva", "rejected": "Elutasítva"}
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
    LOW = "low", "Olcsó"
    MEDIUM = "medium", "Közepes"
    HIGH = "high", "Drága"


class ServiceListing(models.Model):
    PriceCategory = PriceCategory
    PriceUnit = PriceUnit

    master = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="services")
    title = models.CharField("megnevezés", max_length=150)
    description = models.TextField("leírás")
    category = models.ForeignKey(Category, on_delete=models.PROTECT, verbose_name="kategória")
    service_area = models.CharField("működési terület", max_length=200)
    # LEGACY: the price category the services had before the exact price. Not shown and not editable any more;
    # new rows leave it empty. The column stays so no existing service is lost; dropping it is a later team decision.
    price_category = models.CharField("árkategória (régi)", max_length=10, choices=PriceCategory.choices,
                                      null=True, blank=True)
    # The exact price. Empty only on the old rows (the form asks for all of it): they show "Ár egyeztetés alapján".
    price_amount = models.PositiveIntegerField("ár (din)", null=True, blank=True)
    price_unit = models.CharField("egység", max_length=10, choices=PriceUnit.choices, null=True, blank=True)
    price_from = models.BooleanField("kiinduló ár („-tól”)", default=False)
    is_active = models.BooleanField("aktív", default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            # Every rule on the price columns lets NULL through (the old rows have no price).
            one_of("price_category", PriceCategory, "listings_servicelisting_price_category_valid",
                   "Érvénytelen árkategória.", nullable=True),
            one_of("price_unit", PriceUnit, "listings_servicelisting_price_unit_valid", "Érvénytelen egység.",
                   nullable=True),
            models.CheckConstraint(
                condition=Q(price_amount__isnull=True) | Q(price_amount__gte=1, price_amount__lte=MAX_PRICE),
                name="listings_servicelisting_price_amount_range",
                violation_error_message=f"Az árnak 1 és {MAX_PRICE:,} din között kell lennie.".replace(",", " "),
            ),
            models.CheckConstraint(
                condition=Q(price_amount__isnull=True, price_unit__isnull=True)
                | Q(price_amount__isnull=False, price_unit__isnull=False),
                name="listings_servicelisting_price_amount_with_unit",
                violation_error_message="Az összeget és az egységet együtt kell megadni (vagy egyiket sem).",
            ),
            not_empty("title", "listings_servicelisting_title_not_empty", "A megnevezés nem lehet üres."),
        ]
        verbose_name = "szolgáltatás-hirdetés"
        verbose_name_plural = "szolgáltatás-hirdetések"

    def __str__(self):
        return self.title

    @property
    def price_text(self):
        return format_price(self.price_amount, self.price_unit, self.price_from)


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise PermissionDenied("A törlési napló nem módosítható.")

    def delete(self):
        raise PermissionDenied("A törlési napló nem törölhető.")


class DeletionLog(models.Model):
    """Egy törlés nyoma. Csak új sor vehető fel; a meglévő nem módosítható és nem törölhető."""

    deleted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+",
        verbose_name="törölte",
    )
    # Szöveges másolat: a fiók törlése után is látszik, ki törölt.
    deleted_by_label = models.CharField("törölte (név, e-mail)", max_length=420)
    created_at = models.DateTimeField("mikor", auto_now_add=True)
    reason = models.TextField("indok")
    object_type = models.CharField("típus", max_length=80)
    object_id = models.PositiveBigIntegerField("azonosító")
    object_repr = models.TextField("törölt tartalom")

    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [not_empty("reason", "listings_deletionlog_reason_not_empty", "Az indok nem lehet üres.")]
        verbose_name = "törlési naplóbejegyzés"
        verbose_name_plural = "törlési napló"

    def __str__(self):
        return f"{self.object_type} #{self.object_id}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise PermissionDenied("A törlési napló nem módosítható.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise PermissionDenied("A törlési napló nem törölhető.")


class ReportReason(models.TextChoices):
    OFFENSIVE = "offensive", "Sértő vagy durva tartalom"
    INAPPROPRIATE = "inappropriate", "Oda nem illő kép vagy szöveg"
    SCAM = "scam", "Csalás, átverés"
    SPAM = "spam", "Reklám, kéretlen tartalom"
    OTHER = "other", "Egyéb"


class Report(models.Model):
    """Egy hirdetés (image üres) vagy egy hirdetéskép jelentése; az ügyfélszolgálat listájába kerül."""

    Reason = ReportReason

    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="reports",
                                 verbose_name="jelentette")
    ad = models.ForeignKey(Ad, on_delete=models.CASCADE, related_name="reports", verbose_name="hirdetés")
    image = models.ForeignKey(AdImage, null=True, blank=True, on_delete=models.CASCADE, related_name="reports",
                              verbose_name="kép")
    reason = models.CharField("ok", max_length=20, choices=Reason.choices)
    created_at = models.DateTimeField("mikor", auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            one_of("reason", ReportReason, "listings_report_reason_valid", "Válassz egy okot a listából."),
            # Ugyanazt csak egyszer: a hirdetést (kép nélkül) és minden képet külön.
            models.UniqueConstraint(fields=["reporter", "ad"], condition=Q(image__isnull=True),
                                    name="listings_report_once_per_ad", violation_error_message="Ezt már jelentetted."),
            models.UniqueConstraint(fields=["reporter", "image"], condition=Q(image__isnull=False),
                                    name="listings_report_once_per_image", violation_error_message="Ezt már jelentetted."),
        ]
        verbose_name = "jelentés"
        verbose_name_plural = "jelentések"

    def __str__(self):
        return f"{self.ad} – {'kép' if self.image_id else 'hirdetés'}: {self.get_reason_display()}"