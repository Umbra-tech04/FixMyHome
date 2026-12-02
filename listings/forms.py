from datetime import datetime, time, timedelta

from django import forms
from django.db import transaction
from django.utils.translation import gettext_lazy as _
from django.utils import timezone

from accounts.models import MasterProfile
from listings import schedule
from listings.geo import city_coords
from listings.models import Ad, AdImage, Application, ReportReason, ServiceListing

CITY_INPUT = forms.TextInput(attrs={"list": "cities", "autocomplete": "off"})
MAX_IMAGES = 10


def fill_coords(form, text_field):
    """A böngészőből jövő rejtett lat/lng nyer; ha nincs, a település koordinátája a CITIES-táblából."""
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
    coords = city_coords(data.get(text_field))
    if coords:
        data["latitude"], data["longitude"] = coords
    elif text_field not in form.errors:
        form.add_error(text_field, _("Ismeretlen település: válassz a listából, vagy engedélyezd a helymeghatározást."))


class MultipleImageInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleImageField(forms.ImageField):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("widget", MultipleImageInput(attrs={"accept": "image/*", "data-preview": "", "hidden": True}))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        files = data if isinstance(data, (list, tuple)) else [data] if data else []
        if len(files) > MAX_IMAGES:
            raise forms.ValidationError(_("Legfeljebb %(limit)d képet tölthetsz fel.") % {"limit": MAX_IMAGES})
        return [super(MultipleImageField, self).clean(f, initial) for f in files]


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


class MasterProfileForm(forms.ModelForm):
    class Meta:
        model = MasterProfile
        fields = ["professions", "service_area", "contact", "latitude", "longitude", "is_available"]
        labels = {
            "professions": _("Szakmák"), "service_area": _("Település"), "contact": _("Elérhetőség"),
            "is_available": _("Most elérhető vagyok"),
        }
        widgets = {
            "professions": forms.CheckboxSelectMultiple,
            "service_area": CITY_INPUT, "latitude": forms.HiddenInput(), "longitude": forms.HiddenInput(),
            "is_available": forms.CheckboxInput(attrs={"class": "toggle"}),
        }

    def clean(self):
        cleaned = super().clean()
        fill_coords(self, "service_area")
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
        fields = ["message"]
        labels = {"message": _("Rövid üzenet a hirdetőnek")}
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


class ServiceListingForm(forms.ModelForm):
    class Meta:
        model = ServiceListing
        fields = ["title", "category", "description", "service_area", "price_category"]
        labels = {
            "title": _("Megnevezés"), "category": _("Kategória"), "description": _("Leírás"),
            "service_area": _("Működési terület"), "price_category": _("Árkategória"),
        }
        widgets = {
            "title": forms.TextInput(attrs={"placeholder": _("Pl. Háztartási villanyszerelés")}),
            "description": forms.Textarea(attrs={"placeholder": _("Mit vállalsz pontosan?")}),
            "service_area": forms.TextInput(attrs={"list": "cities", "autocomplete": "off", "placeholder": _("Pl. Szabadka és 10 km")}),
        }
