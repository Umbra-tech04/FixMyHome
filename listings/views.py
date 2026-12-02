from datetime import timedelta
from math import isfinite
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _, gettext_lazy, ngettext
from django.views.decorators.http import require_GET, require_POST

from accounts.models import MasterProfile, Role
from accounts.permissions import role_required
from listings import audit, emails, geo, schedule
from listings.forms import (
    AdForm, AdImagesForm, ApplicationForm, JobScheduleForm, LocationForm, MasterProfileForm, ModerationForm,
    ReportForm,
    ServiceListingForm,
)
from listings.models import Ad, Application, Category, DeletionLog, Job, Report, ServiceListing


def _radius(request, default):
    try:
        radius = float(request.GET.get("r", default))
    except (TypeError, ValueError):
        return default
    return min(max(radius, 1), 200) if isfinite(radius) else default


def _session_location(request):
    """A felhasználó helye: {"lat", "lng", "text"} vagy None.

    Előbb a session (ez a legfrissebb), ha ott nincs (pl. kilépés után), akkor a fiókban mentett hely.
    """
    if location := request.session.get("location"):
        return location
    user = request.user
    if user.is_authenticated and user.latitude is not None and user.longitude is not None:
        return {"lat": user.latitude, "lng": user.longitude, "text": user.location_text}
    return None


def home(request):
    """Belépve a szerepkör kezdőoldala (redirect nélkül, mert a kolléga tesztjei 200-at várnak a "/"-re)."""
    if request.user.is_authenticated:
        if request.user.role == Role.USER:
            return nearby_masters(request)
        if request.user.role == Role.MASTER:
            return master_ads(request)
        if request.user.role == Role.SUPPORT:
            return report_list(request)
    return render(request, "home.html")


# --- Felhasználó: hirdetések -------------------------------------------------------------------

@role_required(Role.USER)
def ad_create(request):
    form = AdForm(request.POST or None, request.FILES or None, initial={"category": request.GET.get("kat")})
    if request.method == "POST" and form.is_valid():
        form.instance.owner = request.user
        ad = form.save()
        messages.success(request, _("A hirdetésed megjelent."))
        return redirect("listings:ad_detail", pk=ad.pk)
    return render(request, "listings/ad_form.html", {"form": form, "cities": geo.CITIES})


@role_required(Role.USER)
def ad_edit(request, pk):
    ad = get_object_or_404(Ad, pk=pk, owner=request.user)
    if not ad.is_editable:
        messages.error(request, _("Lezárt vagy visszavont hirdetés nem szerkeszthető."))
        return redirect("listings:ad_detail", pk=ad.pk)
    form = AdForm(request.POST or None, request.FILES or None, instance=ad)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("A hirdetés módosítva."))
        return redirect("listings:ad_detail", pk=ad.pk)
    return render(request, "listings/ad_form.html", {"form": form, "ad": ad, "cities": geo.CITIES})


@role_required(Role.USER)
def my_ads(request):
    ads = Ad.objects.filter(owner=request.user).select_related("category").annotate(application_count=Count("applications"))
    return render(request, "listings/my_ads.html", {"ads": ads})


@role_required(Role.USER)
@require_POST
def ad_set_status(request, pk):
    ad = get_object_or_404(Ad, pk=pk, owner=request.user)
    target = request.POST.get("status")
    # A Folyamatban állapotba csak mester kiválasztásával lehet lépni (choose_master).
    if target not in (Ad.Status.WITHDRAWN, Ad.Status.DONE):
        messages.error(request, _("Ismeretlen állapot."))
        return redirect("listings:ad_detail", pk=ad.pk)
    try:
        if target == Ad.Status.DONE:
            ad.close()  # closes the Job too, in the same transaction
        else:
            ad.transition_to(target)
            ad.save(update_fields=["status"])
    except ValidationError as error:
        messages.error(request, error.messages[0])
    else:
        messages.success(request, _("A hirdetés állapota: %(status)s.") % {"status": ad.get_status_display()})
    return redirect("listings:ad_detail", pk=ad.pk)


@role_required(Role.USER)
@require_POST
def choose_master(request, pk, application_pk):
    ad = get_object_or_404(Ad, pk=pk, owner=request.user)
    application = get_object_or_404(Application.objects.select_related("master"), pk=application_pk, ad=ad)
    try:
        ad.choose(application.master)
    except ValidationError as error:
        messages.error(request, error.messages[0])
    except IntegrityError:
        if not Job.objects.filter(ad=ad).exists():
            raise  # some other rule failed: not a double click, so do not report it as one
        # Parallel double click: the ad already has its Job (the ad change was rolled back).
        messages.error(request, _("Ehhez a hirdetéshez már van munka."))
    else:
        messages.success(request, _("Kiválasztottad: %(name)s.") % {"name": application.master.name})
    return redirect("listings:ad_detail", pk=ad.pk)


# --- Hirdetés részlete és jelentkezés ------------------------------------------------------------

def _can_view_ad(user, ad):
    return user == ad.owner or user.role in (Role.MASTER, Role.SUPPORT)


def _can_report(user, ad):
    """Aki látja a hirdetést, jelentheti – kivéve a saját hirdetőjét és az ügyfélszolgálatot."""
    return _can_view_ad(user, ad) and user != ad.owner and user.role != Role.SUPPORT


def _render_ad_detail(request, ad, application_form=None, report_form=None, moderation_form=None, image_form=None,
                      status=200):
    user = request.user
    context = {"ad": ad, "images": ad.images.all()}
    if user.role == Role.SUPPORT:
        # ?torles=<kép azonosító> a jelentések listájából: azt a képet (vagy a hirdetést) választja ki.
        context["moderation_form"] = moderation_form or ModerationForm(
            ad=ad, initial={"target": request.GET.get("torles", "ad")},
        )
    if _can_report(user, ad):
        # ?jelentes=<kép azonosító> a kép sarkában lévő gombból: azt a képet választja ki, és kinyitja az űrlapot.
        context["report_open"] = report_form is not None or "jelentes" in request.GET
        context["report_form"] = report_form or ReportForm(ad=ad, initial={"target": request.GET.get("jelentes", "ad")})
    if user == ad.owner:
        context["job"] = Job.objects.filter(ad=ad).first()
        context.update(
            applications=ad.applications.select_related("master__master_profile").prefetch_related("master__master_profile__professions"),
            can_withdraw=ad.can_transition_to(Ad.Status.WITHDRAWN),
            can_close=ad.can_transition_to(Ad.Status.DONE),
        )
        if ad.is_editable:
            # Képek utólagos feltöltése a hirdetés oldaláról (pl. ha egy mester több képet kért).
            context["image_form"] = image_form or AdImagesForm(ad=ad)
            context["remaining_images"] = context["image_form"].fields["images"].max_count
    elif user.role == Role.MASTER:
        profile = MasterProfile.objects.filter(user=user).first()
        if profile and None not in (ad.latitude, ad.longitude):
            distance = geo.distance_to_places(ad.latitude, ad.longitude, _master_places(profile), ad.category)
            coords = geo.master_coords(profile)
            if distance is None and coords:  # nem a mester kategóriája: a profil helyétől
                distance = geo.distance_km(*coords, ad.latitude, ad.longitude)
            if distance is not None:
                context["distance"] = distance
        # Only the master the job belongs to sees its time, not the other masters looking at the ad.
        context["job"] = Job.objects.filter(ad=ad, master=user).first()
        context.update(
            my_application=ad.applications.filter(master=user).first(),
            application_form=application_form or ApplicationForm(),
        )
    return render(request, "listings/ad_detail.html", context, status=status)


@login_required
def ad_detail(request, pk):
    ad = get_object_or_404(Ad.objects.select_related("owner", "category", "chosen_master"), pk=pk)
    if not _can_view_ad(request.user, ad):
        raise PermissionDenied
    return _render_ad_detail(request, ad)


@role_required(Role.USER)
@require_POST
def ad_add_images(request, pk):
    ad = get_object_or_404(Ad, pk=pk, owner=request.user)
    if not ad.is_editable:
        messages.error(request, _("Lezárt vagy visszavont hirdetéshez nem tölthetsz fel képet."))
        return redirect("listings:ad_detail", pk=ad.pk)
    form = AdImagesForm(request.POST, request.FILES, ad=ad)
    if not form.is_valid():
        return _render_ad_detail(request, ad, image_form=form, status=400)
    count = len(form.save())
    messages.success(request, ngettext("A kép feltöltve.", "%(count)d kép feltöltve.", count) % {"count": count})
    return redirect(reverse("listings:ad_detail", args=[ad.pk]) + "#kepek")


@login_required
@require_POST
def report_ad(request, pk):
    ad = get_object_or_404(Ad, pk=pk)
    if not _can_report(request.user, ad):
        raise PermissionDenied
    form = ReportForm(request.POST, ad=ad)
    if not form.is_valid():
        return _render_ad_detail(request, ad, report_form=form, status=400)
    try:
        with transaction.atomic():
            Report.objects.create(reporter=request.user, ad=ad, image=form.cleaned_data["target"],
                                  reason=form.cleaned_data["reason"])
    except IntegrityError:  # ugyanazt már jelentette (adatbázis-szabály)
        messages.error(request, _("Ezt már jelentetted, az ügyfélszolgálat hamarosan megnézi."))
    else:
        messages.success(request, _("Köszönjük! A jelentést továbbítottuk az ügyfélszolgálatnak."))
    return redirect("listings:ad_detail", pk=ad.pk)


@role_required(Role.SUPPORT)
@require_POST
def moderate(request, pk):
    """Az ügyfélszolgálat törli a hirdetést vagy egy képét; az indok és minden vele törlődő rekord a naplóba kerül."""
    ad = get_object_or_404(Ad, pk=pk)
    form = ModerationForm(request.POST, ad=ad)
    if not form.is_valid():
        return _render_ad_detail(request, ad, moderation_form=form, status=400)
    image = form.cleaned_data["target"]
    audit.delete_with_log(request.user, image or ad, form.cleaned_data["reason"])
    if image:
        messages.success(request, _("A kép törölve, a törlés bekerült a naplóba."))
        return redirect("listings:ad_detail", pk=ad.pk)
    messages.success(request, _("A hirdetés törölve, a törlés bekerült a naplóba."))
    return redirect("listings:report_list")


@role_required(Role.MASTER)
@require_POST
def apply(request, pk):
    ad = get_object_or_404(Ad, pk=pk)
    if not ad.accepts_applications:
        messages.error(request, _("Erre a hirdetésre már nem lehet jelentkezni."))
        return redirect("listings:ad_detail", pk=ad.pk)
    if ad.applications.filter(master=request.user).exists():
        messages.error(request, _("Erre a hirdetésre már jelentkeztél."))
        return redirect("listings:ad_detail", pk=ad.pk)
    form = ApplicationForm(request.POST)
    if not form.is_valid():
        return _render_ad_detail(request, ad, application_form=form, status=400)
    try:
        with transaction.atomic():
            Application.objects.create(ad=ad, master=request.user, message=form.cleaned_data["message"],
                                       wants_more_images=form.cleaned_data["wants_more_images"])
    except IntegrityError:  # párhuzamos dupla kattintás
        messages.error(request, _("Erre a hirdetésre már jelentkeztél."))
    else:
        messages.success(request, _("Jelentkeztél a hirdetésre."))
    return redirect("listings:ad_detail", pk=ad.pk)


@role_required(Role.MASTER)
@require_POST
def withdraw_application(request, pk):
    ad = get_object_or_404(Ad, pk=pk)
    if not ad.accepts_applications:
        messages.error(request, _("A jelentkezés már nem vonható vissza."))
    elif application := ad.applications.filter(master=request.user).first():
        audit.delete_with_log(request.user, application, audit.OWN_DELETION)
        messages.success(request, _("Visszavontad a jelentkezésed."))
    return redirect("listings:ad_detail", pk=ad.pk)


# --- Felhasználó: hely és közeli mesterek ------------------------------------------------------



def _nearby_masters_page(request, location_form=None, status=200):
    location = _session_location(request)
    radius = _radius(request, 10)
    category = request.GET.get("kat") or None
    masters = suggestion = None
    if location:
        masters = geo.nearby_masters(location["lat"], location["lng"], radius, category)
        if not masters:
            suggestion = geo.suggest_radius(location["lat"], location["lng"], radius, category)
    form = location_form or LocationForm(initial={"location_text": (location or {}).get("text", "")})
    return render(request, "listings/nearby_masters.html", {
        "location": location, "radius": radius, "radius_choices": (5, 10, 20),
        "masters": masters, "suggestion": suggestion, "location_form": form, "cities": geo.CITIES,
        "categories": Category.objects.all(), "category": category,
        "selected_category": Category.objects.filter(name=category).first(),
    }, status=status)


@role_required(Role.USER, Role.SUPPORT)
def nearby_masters(request):
    return _nearby_masters_page(request)


@role_required(Role.USER, Role.SUPPORT)
@require_POST
def save_location(request):
    form = LocationForm(request.POST)
    if not form.is_valid():
        return _nearby_masters_page(request, location_form=form, status=400)
    data = form.cleaned_data
    request.session["location"] = {
        "lat": data["latitude"], "lng": data["longitude"], "text": data["location_text"].strip(),
    }
        # A fiókba is mentjük, hogy kilépés és újabb belépés után is meglegyen.
    user = request.user
    user.latitude, user.longitude, user.location_text = data["latitude"], data["longitude"], data["location_text"].strip()
    user.save(update_fields=["latitude", "longitude", "location_text"])
    next_url = request.POST.get("next")
    if next_url and url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
        return redirect(next_url)
    return redirect("listings:nearby_masters")


@role_required(Role.USER, Role.SUPPORT)
def api_masters(request):
    location = _session_location(request) or {}
    try:
        lat = float(request.GET.get("lat", location.get("lat")))
        lng = float(request.GET.get("lng", location.get("lng")))
    except (TypeError, ValueError):
        return JsonResponse({"error": _("Adj meg érvényes lat és lng paramétert.")}, status=400)
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return JsonResponse({"error": _("A koordináták a megengedett tartományon kívül esnek.")}, status=400)
    radius = _radius(request, 10)
    category = request.GET.get("kat") or None
    masters = geo.nearby_masters(lat, lng, radius, category)
    selected = Category.objects.filter(name=category).first()
    return JsonResponse({
        "radius_km": radius,
        "masters": [{
            "id": p.user_id, "name": p.user.name, "profession": str(p.trade),
            "professions": [str(c) for c in p.professions.all()], "city": p.area,
            "distance_km": round(p.distance, 1), "lat": p.latitude, "lng": p.longitude,
            # Ajánlatot csak a felhasználó kérhet (az ügyfélszolgálatnak az ad_create 403).
            "request_url": f"{reverse('listings:ad_create')}?kat={selected.pk if selected else p.trade.pk}"
            if request.user.role == Role.USER else None,
            "services": [{
                "title": s.title, "category": str(s.category), "area": s.service_area,
                "price": s.price_text,
            } for s in p.services],
        } for p in masters],
        "suggest_radius": None if masters else geo.suggest_radius(lat, lng, radius, category),
    })


# --- Mester -------------------------------------------------------------------------------------

@role_required(Role.MASTER)
def master_profile(request):
    profile = MasterProfile.objects.select_related("company").filter(user=request.user).first()
    if profile is None:
        profile = MasterProfile(user=request.user)
    form = MasterProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        if profile.pk is None:
            form.save()
        else:
            # update_fields: a company ne íródjon felül; az M2M (professions) nem mező, azt a save_m2m menti.
            form.save(commit=False).save(update_fields=[name for name in form.fields if name != "professions"])
            form.save_m2m()
        messages.success(request, _("Az adataid elmentve."))
        return redirect("listings:master_profile")
    return render(request, "listings/master_profile.html", {"form": form, "cities": geo.CITIES})


def _master_places(profile):
    """A bejelentkezett mester helyszínei (lásd geo.master_places)."""
    return geo.master_places(profile, geo.active_services([profile.user_id]).get(profile.user_id, []))


def _master_open_ads(request):
    """A mester nyitott hirdetései (a master_ads oldal és az /api/hirdetesek/ közös szűrése).

    ?r= körzet (km), ?kat= a mester egyik szakmájának neve. Az ads None, ha nincs szakmája vagy helye.
    """
    profile = MasterProfile.objects.filter(user=request.user).prefetch_related("professions").first()
    places = _master_places(profile) if profile else []
    radius = _radius(request, 20)
    category = request.GET.get("kat") or None
    ads = geo.nearby_open_ads([p for p in places if category in (None, p[0].name)], radius) if places else None
    return profile, places, ads, radius, category


@role_required(Role.MASTER)
def master_ads(request):
    profile, places, ads, radius, category = _master_open_ads(request)
    # A fejlécbe: "Szakma (terület)", minden szakma egyszer, az első (a profil) területével.
    trades = {}
    for trade, __, area in places:  # a _ itt a gettext
        trades.setdefault(trade, f"{trade} ({area})")
    return render(request, "listings/master_ads.html", {
        "profile": profile, "trades": trades.values(), "categories": list(trades), "category": category,
        "center": geo.master_coords(profile) if profile else None,
        "ads": ads, "radius": radius, "radius_choices": (10, 20, 50),
        "applied_ids": set(Application.objects.filter(master=request.user).values_list("ad_id", flat=True)),
    })


@role_required(Role.MASTER)
@require_GET
def api_master_ads(request):
    """A mester térképe: a nyitott hirdetések a szakmáiban, a körzetén belül (?r=, ?kat=), a legközelebbi elöl."""
    profile, __, ads, radius, __ = _master_open_ads(request)
    center = geo.master_coords(profile) if profile else None
    applied = set(Application.objects.filter(master=request.user).values_list("ad_id", flat=True))
    return JsonResponse({
        "radius_km": radius,
        "center": {"lat": center[0], "lng": center[1]} if center else None,
        "ads": [{
            "id": ad.pk, "title": ad.title, "description": ad.description,
            "category": str(ad.category), "category_key": ad.category.name, "city": ad.location_text,
            "distance_km": round(ad.distance, 1), "lat": ad.latitude, "lng": ad.longitude,
            "created_at": ad.created_at.isoformat(), "applied": ad.pk in applied,
            "url": reverse("listings:ad_detail", args=[ad.pk]),
        } for ad in ads or []],
    })


JOB_FILTERS = {
    "assigned": (gettext_lazy("Elvállalva"), Job.Status.ASSIGNED),
    "in_progress": (gettext_lazy("Folyamatban"), Job.Status.IN_PROGRESS),
    "closed": (gettext_lazy("Lezárva"), Job.Status.DONE),
    "all": (gettext_lazy("Mind"), None),
}


@role_required(Role.MASTER)
def my_jobs(request):
    selected = request.GET.get("allapot", "all")
    if selected not in JOB_FILTERS:
        selected = "all"
    jobs = Job.objects.filter(master=request.user).select_related("ad__owner", "ad__category")
    status = JOB_FILTERS[selected][1]
    if status:
        jobs = jobs.filter(status=status)
    filters = [(key, label) for key, (label, __) in JOB_FILTERS.items()]
    return render(request, "listings/my_jobs.html", {"jobs": jobs, "selected": selected, "filters": filters})


@role_required(Role.MASTER)
@require_POST
def job_start(request, pk):
    with transaction.atomic():
        # Locked: the owner closing the ad at the same moment cannot be overwritten by this save.
        job = get_object_or_404(Job.objects.select_for_update(), pk=pk, master=request.user)
        try:
            job.start()
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            messages.success(request, _("A munka megkezdődött."))
    return redirect("listings:my_jobs")


@role_required(Role.MASTER)
def job_schedule(request, pk):
    with transaction.atomic():
        jobs = Job.objects.select_related("ad")
        if request.method == "POST":
            # Locked, so the can_schedule check below sees the job as the owner's concurrent close left it.
            # Only the job row ("self"): ad.close() locks the ad first, so locking the ad here could deadlock.
            jobs = jobs.select_for_update(of=("self",))
        job = get_object_or_404(jobs, pk=pk, master=request.user)
        if not job.can_schedule:
            messages.error(request, _("Lezárt munkához már nem adható meg időpont."))
            return redirect("listings:my_jobs")
        initial = {}
        if job.scheduled_at:
            local = timezone.localtime(job.scheduled_at)
            initial = {"date": local.date(), "hour": local.hour}
        form = JobScheduleForm(request.POST if request.method == "POST" else None, initial=initial)
        conflicts, confirm_value = [], ""
        if request.method == "POST" and form.is_valid():
            new_time = form.cleaned_data["scheduled_at"]
            # Saving the time it already has changes nothing, so there is nothing to warn about (two jobs may
            # already share the hour from an earlier, confirmed move).
            conflicts = [] if new_time == job.scheduled_at else schedule.conflicting_jobs(job, new_time)
            # A conflict is only a warning: the second button ("Mentés mégis") sends the exact time it warned about
            # in confirm_conflict, and that saves. A master who changes the time after the warning is warned again.
            confirm_value = new_time.isoformat()
            if not conflicts or request.POST.get("confirm_conflict") == confirm_value:
                old_time = job.scheduled_at
                if old_time != new_time:
                    job.scheduled_at = new_time
                    job.save(update_fields=["scheduled_at"])
                    if old_time is not None:  # the first time is not a move: nobody is told
                        emails.send_job_rescheduled_email(request, job, old_time)
                messages.success(request, _("Az időpont elmentve."))
                return redirect("listings:my_jobs")
    status = 400 if request.method == "POST" and not conflicts else 200
    context = {"job": job, "form": form, "conflicts": conflicts, "confirm_value": confirm_value}
    return render(request, "listings/job_schedule.html", context, status=status)


def _calendar_url(view, day):
    return f"{reverse('listings:calendar')}?{urlencode({'nezet': view, 'datum': day.isoformat()})}"


@role_required(Role.MASTER)
@require_GET
def calendar(request):
    """The master's own calendar: a week (Monday first, the default) or a day with its hourly free/busy slots."""
    today = timezone.localdate()
    view = schedule.parse_view(request.GET.get("nezet"))
    day = schedule.parse_day(request.GET.get("datum"), today)
    first_day, length = (schedule.week_start(day), 7) if view == "het" else (day, 1)
    events = schedule.events_between(request.user, *schedule.bounds(first_day, length))
    before, after = schedule.neighbours(view, day)
    context = {
        "view": view, "day": day, "first_day": first_day, "last_day": first_day + timedelta(days=length - 1),
        "prev_url": _calendar_url(view, before) if before else None,
        "next_url": _calendar_url(view, after) if after else None,
        "today_url": _calendar_url(view, today),
        "tabs": [(key, label, _calendar_url(key, day)) for key, label in (("het", _("Hét")), ("nap", _("Nap")))],
    }
    if view == "het":
        context["days"] = schedule.build_week(events, first_day, today)
        for item in context["days"]:
            item.url = _calendar_url("nap", item.date)  # the header of a day opens the day view
    else:
        context["slots"], context["outside"] = schedule.build_day(events)
    return render(request, "listings/calendar.html", context)


@role_required(Role.MASTER)
def service_list(request):
    services = ServiceListing.objects.filter(master=request.user).select_related("category")
    return render(request, "listings/service_list.html", {"services": services})


@role_required(Role.MASTER)
def service_form(request, pk=None):
    service = get_object_or_404(ServiceListing, pk=pk, master=request.user) if pk else ServiceListing(master=request.user)
    form = ServiceListingForm(request.POST or None, instance=service)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("A szolgáltatás elmentve."))
        return redirect("listings:service_list")
    return render(request, "listings/service_form.html", {"form": form, "service": service, "cities": geo.CITIES})


@role_required(Role.MASTER)
@require_POST
def service_toggle(request, pk):
    service = get_object_or_404(ServiceListing, pk=pk, master=request.user)
    service.is_active = not service.is_active
    service.save(update_fields=["is_active"])
    messages.success(request, _("A szolgáltatás újra aktív.") if service.is_active else _("A szolgáltatás szüneteltetve."))
    return redirect("listings:service_list")


@role_required(Role.MASTER)
def service_delete(request, pk):
    service = get_object_or_404(ServiceListing, pk=pk, master=request.user)
    if request.method == "POST":
        audit.delete_with_log(request.user, service, audit.OWN_DELETION)
        messages.success(request, _("A szolgáltatás törölve."))
        return redirect("listings:service_list")
    return render(request, "listings/service_confirm_delete.html", {"service": service})


# --- Ügyfélszolgálat ----------------------------------------------------------------------------

@role_required(Role.SUPPORT)
@require_GET
def deletion_log(request):
    return render(request, "listings/deletion_log.html", {"entries": DeletionLog.objects.all()})


AD_FILTERS = {
    "all": (gettext_lazy("Mind"), None),
    **{status.value: (status.label, status.value) for status in Ad.Status},
}


@role_required(Role.SUPPORT)
@require_GET
def all_ads(request):
    """Az ügyfélszolgálat minden hirdetést lát, állapot szerint szűrve."""
    selected = request.GET.get("allapot", "all")
    if selected not in AD_FILTERS:
        selected = "all"
    ads = Ad.objects.select_related("owner", "category").annotate(application_count=Count("applications"))
    if status := AD_FILTERS[selected][1]:
        ads = ads.filter(status=status)
    filters = [(key, label) for key, (label, __) in AD_FILTERS.items()]
    return render(request, "listings/all_ads.html", {"ads": ads, "selected": selected, "filters": filters})


@role_required(Role.SUPPORT)
@require_GET
def report_list(request):
    reports = Report.objects.select_related("reporter", "ad", "image")
    return render(request, "listings/report_list.html", {"reports": reports})
