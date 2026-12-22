import re
from datetime import datetime, time, timedelta

from django import forms
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from django.utils import timezone

from accounts.models import MasterProfile
from listings.geo import GeocodingError, resolve_coords
from listings import schedule
from listings.models import (
    Ad, AdImage, Application, JobPhoto, Rating, ReferenceImage, ReportReason, ServiceListing, validate_image_upload,
)
from listings.pricing import MAX_PRICE, PriceUnit

CITY_INPUT = forms.TextInput(attrs={"list": "cities", "autocomplete": "off"})
MAX_IMAGES = 10


def fill_coords(form, text_field):
    """A böngészőből jövő rejtett lat/lng nyer; ha nincs, a beírt címből számolunk (helyi tábla, majd OpenStreetMap)."""
    data = form.cleaned_data
    lat, lng = data.get("latitude"), data.get("longitude")
    coords_given = lat is not None and lng is not None
    # Szerkesztéskor a régi rejtett koordináták maradnának, ha csak a település változott.
    if text_field in form.changed_data and not {"latitude", "longitude"} & set(form.changed_data):
        coords_given = False
    if coords_given:
        if not (-90 <= lat <= 90 and -180 <= lng <= 180):
            form.add_error(text_field, _("Érvénytelen koordináták."))
        return
    if text_field in form.errors:
        return
    try:
        coords = resolve_coords(data.get(text_field))
    except GeocodingError:
        form.add_error(text_field, _("A címkereső most nem érhető el. Válassz a listából, vagy próbáld újra később."))
        return
    if coords:
        data["latitude"], data["longitude"] = coords
    else:
        form.add_error(
            text_field,
            _("Ismeretlen település vagy cím. Írd be pontosabban (utca, házszám, település), vagy engedélyezd a helymeghatározást."),
        )


class MultipleImageInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleImageInput(attrs={"accept": "image/*", "data-preview": "", "hidden": True}))
        super().__init__(*args, **kwargs)
        # Ennyi kép tölthető még fel; meglévő hirdetésnél a form a már feltöltött képekkel csökkenti.
        self.max_count = self.max_total = MAX_IMAGES
        # Run on every file before it is opened as an image (e.g. validate_image_upload: size and type).
        self.file_validators = []
        self.left_message = _("Egy hirdetéshez legfeljebb %(limit)d kép tartozhat, ehhez még %(left)d tölthető fel.")

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data] if data else []
        if not files and self.required:
            raise forms.ValidationError(_("Válassz ki legalább egy képet."), code="required")
        if len(files) > self.max_count:
            if self.max_count == self.max_total:
                raise forms.ValidationError(_("Legfeljebb %(limit)d képet tölthetsz fel.") % {"limit": self.max_total})
            raise forms.ValidationError(self.left_message % {"limit": self.max_total, "left": self.max_count})
        for file in files:
            for validator in self.file_validators:
                validator(file)
        return [super(MultipleImageField, self).clean(f, initial) for f in files]


def remaining_images(ad):
    """Ennyi kép tölthető még fel a hirdetéshez (0, ha megvan a MAX_IMAGES)."""
    return max(MAX_IMAGES - ad.images.count(), 0) if ad.pk else MAX_IMAGES


class AdForm(forms.ModelForm):
    images = MultipleImageField(label=_("Képek"), required=False)

    class Meta:
        model = Ad
        fields = ["title", "description", "category", "location_text", "latitude", "longitude"]
        labels = {"title": _("Cím"), "description": _("Leírás"), "category": _("Szakma"), "location_text": _("Település")}
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": _("Pl. Csöpög a konyhai csap")}),
            "description": forms.Textarea(attrs={"placeholder": _("Mi a gond, mióta, mekkora a munka?")}),
            "location_text": forms.TextInput(attrs={"list": "cities", "autocomplete": "off", "placeholder": _("Pl. Szabadka")}),
            "latitude": forms.HiddenInput(), "longitude": forms.HiddenInput(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].empty_label = _("Válassz…")
        self.fields["images"].max_count = remaining_images(self.instance)

    def clean(self):
        cleaned = super().clean()
        fill_coords(self, "location_text")
        return cleaned

    @transaction.atomic
    def save(self, commit=True):
        ad = super().save()
        for image in self.cleaned_data["images"]:
            AdImage.objects.create(ad=ad, image=image)
        return ad


class AdImagesForm(forms.Form):
    """Képek utólagos feltöltése a hirdetés oldaláról (pl. ha egy mester több képet kért)."""

    images = MultipleImageField(label=_("Képek hozzáadása"))

    def __init__(self, *args, ad, **kwargs):
        super().__init__(*args, **kwargs)
        self.ad = ad
        self.fields["images"].max_count = remaining_images(ad)

    @transaction.atomic
    def save(self):
        return [AdImage.objects.create(ad=self.ad, image=image) for image in self.cleaned_data["images"]]


class JobPhotosForm(forms.Form):
    """US-4: a mester fotói a kész munkáról. Legalább egy kép kötelező; telefonon a kamera is megnyitható. A méretet
    és a típust a validate_image_upload nézi (mint a referenciaképeknél), a kicsinyítés a JobPhoto modellben van."""

    photos = MultipleImageField(label=_("A kész munka fotói"), widget=MultipleImageInput(attrs={
        "accept": "image/*", "capture": "environment", "data-preview": "", "hidden": True,
    }))

    def __init__(self, *args, job, **kwargs):
        super().__init__(*args, **kwargs)
        self.job = job
        self.remaining = max(JobPhoto.MAX_COUNT - job.photos.count(), 0)
        self.fields["photos"].max_count = self.remaining
        self.fields["photos"].max_total = JobPhoto.MAX_COUNT
        # Before Pillow opens the file: a too big or wrong type file gets its own, clear message.
        self.fields["photos"].file_validators = [validate_image_upload]
        self.fields["photos"].left_message = _(
            "Egy munkához legfeljebb %(limit)d fotó tartozhat, ehhez még %(left)d tölthető fel.")

    @transaction.atomic
    def save(self):
        return [JobPhoto.objects.create(job=self.job, image=image) for image in self.cleaned_data["photos"]]


class CommentField(forms.CharField):
    """A browser sends a line break as two characters (CRLF), but its maxlength and the counter count one: without
    this, a 500-character text with line breaks would be refused as too long."""

    def to_python(self, value):
        return super().to_python(value).replace("\r\n", "\n")


class RatingForm(forms.ModelForm):
    """US-3: stars and an optional comment. The rules (who, when, limits) are in the Rating model and listings.ratings;
    the view gives an instance with its job and author."""

    stars = forms.TypedChoiceField(
        label=_("Hány csillagot adsz?"), coerce=int, widget=forms.RadioSelect,
        choices=[(n, n) for n in range(Rating.MIN_STARS, Rating.MAX_STARS + 1)],
        error_messages={"required": _("Válaszd ki, hány csillagot adsz."),
                        "invalid_choice": _("Válaszd ki, hány csillagot adsz.")},
    )
    comment = CommentField(
        label=_("Vélemény a mesterről"), required=False, max_length=Rating.COMMENT_MAX,
        widget=forms.Textarea(attrs={"rows": 4}),
    )

    class Meta:
        model = Rating
        fields = ["stars", "comment"]


class MasterProfileForm(forms.ModelForm):
    class Meta:
        model = MasterProfile
        fields = ["professions", "service_area", "contact", "latitude", "longitude", "is_available",
                  "qualification", "bio"]
        labels = {
            "professions": _("Szakmák"), "service_area": _("Település"), "contact": _("Elérhetőség"),
            "is_available": _("Most elérhető vagyok"), "qualification": _("Képzettség"), "bio": _("Bemutatkozás"),
        }
        help_texts = {"service_area": _("Ahol dolgozol: ennek a környékén látod a hirdetéseket.")}
        widgets = {
            "professions": forms.CheckboxSelectMultiple,
            "service_area": CITY_INPUT, "latitude": forms.HiddenInput(), "longitude": forms.HiddenInput(),
            "is_available": forms.CheckboxInput(attrs={"class": "toggle"}),
            "qualification": forms.TextInput(attrs={"placeholder": _("Pl. okleveles villanyszerelő, 15 év tapasztalat")}),
            "bio": forms.Textarea(attrs={"rows": 4, "maxlength": 1000,
                                         "placeholder": _("Pár mondat magadról és a munkáidról.")}),
        }

    def clean(self):
        cleaned = super().clean()
        fill_coords(self, "service_area")
        return cleaned

    def save(self, commit=True):
        if self.instance.pk is None or not commit:
            return super().save(commit)
        # update_fields: only the form's own fields, so a company set meanwhile (an accepted invitation) is not
        # overwritten; professions is M2M, not a column: save_m2m stores it.
        profile = super().save(commit=False)
        profile.save(update_fields=[name for name in self.fields if name != "professions"])
        self.save_m2m()
        return profile


class ReferenceImageForm(forms.ModelForm):
    """US-6: a mester egy referenciaképet tölt fel rövid leírással (a kép mérete és típusa a modellben van)."""

    class Meta:
        model = ReferenceImage
        fields = ["image", "caption"]
        labels = {"image": _("Kép"), "caption": _("Rövid leírás")}
        widgets = {
            "image": forms.ClearableFileInput(attrs={"accept": "image/jpeg,image/png,image/webp,image/gif"}),
            "caption": forms.TextInput(attrs={"placeholder": _("Pl. Fürdőszoba felújítása, 2025"), "maxlength": 150}),
        }

    def __init__(self, *args, master, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.master = master

    def clean_caption(self):
        return self.cleaned_data["caption"].strip()

    def clean(self):
        cleaned = super().clean()
        if ReferenceImage.objects.filter(master=self.instance.master).count() >= ReferenceImage.MAX_COUNT:
            raise forms.ValidationError(
                _("Legfeljebb %(limit)d referenciaképed lehet. Törölj egyet, ha újat töltenél fel.")
                % {"limit": ReferenceImage.MAX_COUNT},
            )
        return cleaned


class LocationForm(forms.Form):
    location_text = forms.CharField(label=_("Település vagy cím"), max_length=200, required=False, widget=forms.TextInput(
        attrs={"list": "cities", "autocomplete": "off", "placeholder": _("Település vagy irsz.")},
    ))
    latitude = forms.FloatField(required=False, widget=forms.HiddenInput())
    longitude = forms.FloatField(required=False, widget=forms.HiddenInput())

    def clean(self):
        cleaned = super().clean()
        fill_coords(self, "location_text")
        return cleaned


class ApplicationForm(forms.ModelForm):
    class Meta:
        model = Application
        fields = ["message", "wants_more_images"]
        labels = {"message": _("Rövid üzenet a hirdetőnek"), "wants_more_images": _("Kérek még képet a hirdetőtől")}
        help_texts = {"wants_more_images": _("A hirdető látja a kérésed, és a hirdetéséhez újabb képeket tölthet fel.")}
        widgets = {"message": forms.Textarea(attrs={"rows": 3, "maxlength": 500})}

    def clean_message(self):
        message = self.cleaned_data["message"].strip()
        if len(message) > 500:
            raise forms.ValidationError(_("Legfeljebb 500 karakter lehet."))
        return message


class ReportForm(forms.Form):
    target = forms.ChoiceField(label=_("Mit jelentesz?"))
    reason = forms.ChoiceField(label=_("Mi a gond vele?"), choices=ReportReason.choices, widget=forms.RadioSelect)

    def __init__(self, *args, ad, **kwargs):
        super().__init__(*args, **kwargs)
        self.images = list(ad.images.all())
        self.fields["target"].choices = [("ad", _("A hirdetést"))] + [
            (str(image.pk), _("A(z) %(number)d. képet") % {"number": number}) for number, image in enumerate(self.images, 1)
        ]

    def clean_target(self):
        """None = maga a hirdetés, különben a hirdetés egyik képe (más hirdetés képe a választékban sincs)."""
        target = self.cleaned_data["target"]
        return None if target == "ad" else next(image for image in self.images if str(image.pk) == target)


class ModerationForm(ReportForm):
    """Ügyfélszolgálat: a hirdetés vagy egy képének törlése, indoklással (a törlési naplóba kerül)."""

    reason = forms.CharField(label=_("Indoklás"), max_length=500, widget=forms.Textarea(attrs={"rows": 2, "maxlength": 500}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["target"].label = _("Mit törölsz?")


class ContentReportForm(forms.Form):
    """US-12: the report of one rating, service, profile or reference picture or job photo (listings.moderation)."""

    reason = forms.ChoiceField(label=_("Mi a gond vele?"), choices=ReportReason.choices, widget=forms.RadioSelect)


class ContentModerationForm(forms.Form):
    """Ügyfélszolgálat: egy értékelés, szolgáltatás vagy kép törlése, indoklással (a naplóba és a szerzőnek megy)."""

    reason = forms.CharField(label=_("Indoklás"), max_length=500, widget=forms.Textarea(attrs={"rows": 2, "maxlength": 500}))


class JobScheduleForm(forms.Form):
    """Day + whole hour, read in the current time zone (Europe/Belgrade); cleaned_data["scheduled_at"] is an aware
    datetime that Django stores as UTC."""

    # A master who opens the form at 10:03 can still pick 10:00 today.
    GRACE = timedelta(minutes=5)

    date = forms.DateField(label=_("Nap"), widget=forms.DateInput(
        attrs={"type": "date", "max": schedule.MAX_DAY.isoformat()}, format="%Y-%m-%d",
    ))
    hour = forms.TypedChoiceField(
        label=_("Óra"), coerce=int, choices=[(hour, f"{hour:02d}:00") for hour in schedule.HOURS],
    )

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("date") and cleaned["date"] > schedule.MAX_DAY:
            # The calendar shows no later day, so a job there would be set but never seen.
            self.add_error("date", _("Ennél későbbi napot nem adhatsz meg."))
        elif "date" in cleaned and "hour" in cleaned:
            local = datetime.combine(cleaned["date"], time(cleaned["hour"]))
            # 07:00-19:59 never meets a daylight-saving switch (they happen at 02:00-03:00), so it is unambiguous.
            scheduled_at = timezone.make_aware(local)
            if scheduled_at < timezone.now() - self.GRACE:
                self.add_error("date", _("Múltbeli időpontot nem adhatsz meg."))
            else:
                cleaned["scheduled_at"] = scheduled_at
        return cleaned


class InspectionForm(JobScheduleForm):
    """The master's proposed time for an on-site look at the work: the same day + whole hour as a job's time.

    optional=True (the application form): both fields may stay empty, then cleaned_data["scheduled_at"] is None.
    The prefix keeps its field names apart from the application form's in the same <form>."""

    prefix = "inspection"

    def __init__(self, *args, optional=False, **kwargs):
        super().__init__(*args, **kwargs)
        self.optional = optional
        self.fields["date"].label = _("Megtekintés napja")
        self.fields["hour"].label = _("Megtekintés órája")
        if optional:
            for field in self.fields.values():
                field.required = False
            self.fields["hour"].choices = [("", "--:--"), *self.fields["hour"].choices]
            self.fields["hour"].empty_value = None

    def clean(self):
        if self.optional:
            day, hour = self.cleaned_data.get("date"), self.cleaned_data.get("hour")
            if day is None and hour is None and not self.errors:
                self.cleaned_data["scheduled_at"] = None
                return self.cleaned_data
            if day is None and "date" not in self.errors:
                self.add_error("date", _("Add meg a megtekintés napját is."))
            if hour is None and "hour" not in self.errors:
                self.add_error("hour", _("Add meg a megtekintés óráját is."))
        return super().clean()


class ServiceListingForm(forms.ModelForm):
    # Text, not IntegerField: "3 000" (with a space, a no-break space or a thin space) has to be accepted too.
    price_amount = forms.CharField(
        label=_("Ár (din)"), max_length=20, error_messages={"required": _("Add meg az árat.")},
        widget=forms.TextInput(attrs={"inputmode": "numeric", "autocomplete": "off", "placeholder": _("Pl. 3 000")}),
    )
    price_unit = forms.ChoiceField(
        label=_("Egység"), choices=[("", _("Válassz…")), *PriceUnit.choices],
        error_messages={"required": _("Válaszd ki az egységet.")},
    )
    price_from = forms.BooleanField(label=_("Kiinduló ár („-tól”)"), required=False)

    class Meta:
        model = ServiceListing
        fields = ["title", "category", "description", "service_area", "price_amount", "price_unit", "price_from"]
        labels = {
            "title": _("Megnevezés"), "category": _("Kategória"), "description": _("Leírás"),
            "service_area": _("Működési terület"),
        }
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": _("Pl. Háztartási villanyszerelés")}),
            "description": forms.Textarea(attrs={"placeholder": _("Mit vállalsz pontosan?")}),
            "service_area": forms.TextInput(attrs={"list": "cities", "autocomplete": "off", "placeholder": _("Pl. Szabadka és 10 km")}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].empty_label = _("Válassz…")

    def clean_price_amount(self):
        # \s covers the space, the no-break space (U+00A0) and the thin no-break space (U+202F). Digits are
        # 0-9 only: no sign, no decimals, no other scripts' digits (int() would accept those).
        text = re.sub(r"\s+", "", self.cleaned_data["price_amount"])
        if not re.fullmatch(r"[0-9]+", text):
            raise forms.ValidationError(_("Az árat egész számban add meg, pl. 3000 vagy 3 000."))
        amount = int(text)
        if not 1 <= amount <= MAX_PRICE:
            raise forms.ValidationError(_("Az árnak 1 és %(max)s din között kell lennie.") % {"max": f"{MAX_PRICE:,}".replace(",", " ")})
        return amount
