from datetime import timedelta
from math import isfinite
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Count, F
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _, gettext_lazy, ngettext
from django.views.decorators.http import require_GET, require_POST

from accounts.forms import AccountProfileForm
from accounts.models import Company, CompanyStatus, MasterProfile, Role, User
from accounts.permissions import role_required
from accounts.views import company_invitation_list
from listings import audit, emails, geo, moderation, ratings, schedule
from listings.forms import (
    AdForm, AdImagesForm, ApplicationForm, ContentModerationForm, ContentReportForm, InspectionForm, JobPhotosForm,
    JobScheduleForm, LocationForm, MasterProfileForm, ModerationForm, RatingForm, ReferenceImageForm, ReportForm,
    ServiceListingForm,
)
from listings.models import Ad, Application, Category, DeletionLog, Job, Rating, ReferenceImage, Report, ServiceListing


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
        if Company.objects.filter(user=request.user, status=CompanyStatus.APPROVED).exists():
            return company_invitation_list(request)
    return render(request, "home.html")


# --- Felhasználó: hirdetések -------------------------------------------------------------------

def _requested_master(value):
    try:
        pk = int(value)
    except (TypeError, ValueError):
        return None
    return (User.objects.filter(pk=pk, role=Role.MASTER, is_active=True, master_profile__isnull=False)
            .select_related("master_profile").first())


@role_required(Role.USER)
def ad_create(request):
    form = AdForm(request.POST or None, request.FILES or None, initial={"category": request.GET.get("kat")})
    master = _requested_master(request.POST.get("mester") if request.method == "POST" else request.GET.get("mester"))
    if request.method == "POST" and form.is_valid():
        form.instance.owner = request.user
        ad = form.save()
        if master:
            emails.send_offer_request_email(request, master, ad)
            messages.success(request, _("A hirdetésed megjelent. %(name)s értesítést kapott róla, és jelentkezhet rá.")
                             % {"name": master.name})
        else:
            messages.success(request, _("A hirdetésed megjelent."))
        return redirect("listings:ad_detail", pk=ad.pk)
    return render(request, "listings/ad_form.html", {"form": form, "cities": geo.CITIES, "requested_master": master})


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


def _support_context(request, ad, forms):
    if "moderation_form" in forms:
        return {}
    # ?torles=<kép azonosító> a jelentések listájából: azt a képet (vagy a hirdetést) választja ki.
    return {"moderation_form": ModerationForm(ad=ad, initial={"target": request.GET.get("torles", "ad")})}


def _reporter_context(request, ad, forms):
    # ?jelentes=<kép azonosító> a kép sarkában lévő gombból: azt a képet választja ki, és kinyitja az űrlapot.
    context = {"report_open": "report_form" in forms or "jelentes" in request.GET}
    if "report_form" not in forms:
        context["report_form"] = ReportForm(ad=ad, initial={"target": request.GET.get("jelentes", "ad")})
    return context


def _job_photos_context(job, user, forms):
    """US-4: the photos of the finished work, for the owner and the job's master; the upload form for the master."""
    if job is None:
        return {}
    context = {"job_photos": job.photos.all()}
    if job.master_id == user.pk and job.can_upload_photos:
        context["photo_form"] = forms.get("photo_form") or JobPhotosForm(job=job)
    return context


def _job_confirm_context(job, user):
    """US-4, two-sided confirmation: what the job's master or the ad's owner sees of it on the ad page."""
    if job is None or job.status == Job.Status.DISPUTED:
        return {}
    is_master = job.master_id == user.pk
    mine = job.master_confirmed_at if is_master else job.customer_confirmed_at
    context = {"show_confirmation": True, "can_confirm": job.can_confirm and mine is None}
    if is_master and context["can_confirm"]:
        if job.status != Job.Status.IN_PROGRESS:
            context.update(can_confirm=False, confirm_hint=_("A „Kész” gomb a munka megkezdése után jelenik meg."))
        elif not job.has_completion_photos:
            context["confirm_hint"] = _("Mielőtt igazolod, tölts fel legalább egy fotót a kész munkáról.")
    return context


def _owner_context(ad, forms):
    job = Job.objects.filter(ad=ad).select_related("rating").first()
    my_rating = getattr(job, "rating", None)
    disputed = job is not None and job.status == Job.Status.DISPUTED
    context = {
        "job": job,
        "applications": ratings.attach(ad.applications.select_related("master__master_profile")
                                       .prefetch_related("master__master_profile__professions"), "master"),
        "can_withdraw": ad.can_transition_to(Ad.Status.WITHDRAWN),
        # With a job, the owner does not close the ad alone: both sides confirm it (_job_confirm_context).
        "can_close": ad.can_transition_to(Ad.Status.DONE) and job is None,
        "can_complain": job is not None and job.can_complain,
        "can_rate": job is not None and ratings.can_rate(ad.owner, job),
        "my_rating": my_rating,
        "can_edit_rating": my_rating is not None and my_rating.is_editable(),
        "complaint": job.tickets.order_by("-created_at").first() if disputed else None,
    }
    if ad.is_editable:
        # Képek utólagos feltöltése a hirdetés oldaláról (pl. ha egy mester több képet kért).
        image_form = forms.get("image_form") or AdImagesForm(ad=ad)
        context.update(image_form=image_form, remaining_images=image_form.fields["images"].max_count)
    return context


def _master_context(ad, user, forms):
    context = {
        # Only the master the job belongs to sees its time, not the other masters looking at the ad.
        "job": Job.objects.filter(ad=ad, master=user).first(),
        "my_application": ad.applications.filter(master=user).first(),
    }
    if "application_form" not in forms:
        context["application_form"] = ApplicationForm()
    if "inspection_form" not in forms:
        context["inspection_form"] = InspectionForm(optional=context["my_application"] is None)
    profile = MasterProfile.objects.filter(user=user).first()
    if profile and None not in (ad.latitude, ad.longitude):
        distance = geo.distance_to_places(ad.latitude, ad.longitude, _master_places(profile), ad.category)
        coords = geo.master_coords(profile)
        if distance is None and coords:  # nem a mester kategóriája: a profil helyétől
            distance = geo.distance_km(*coords, ad.latitude, ad.longitude)
        if distance is not None:
            context["distance"] = distance
    return context


def _render_ad_detail(request, ad, status=200, **forms):
    """The ad page; `forms` are the bound (invalid) forms of a failed POST, e.g. moderation_form=form. They win over
    the role's empty default forms."""
    user = request.user
    context = {"ad": ad, "images": ad.images.all()}
    if user.role == Role.SUPPORT:
        context.update(_support_context(request, ad, forms))
    if _can_report(user, ad):
        context.update(_reporter_context(request, ad, forms))
    if user == ad.owner:
        context.update(_owner_context(ad, forms))
    elif user.role == Role.MASTER:
        context.update(_master_context(ad, user, forms))
    context.update(_job_photos_context(context.get("job"), user, forms))
    context.update(_job_confirm_context(context.get("job"), user))
    context.update(forms)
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
    image, reason = form.cleaned_data["target"], form.cleaned_data["reason"]
    with transaction.atomic():
        audit.delete_with_log(request.user, image or ad, reason)
        # US-12: the author learns about it too (the ad's title: an image has no name of its own).
        emails.send_content_deleted_email(ad.owner, (image or ad)._meta.verbose_name, ad.title, reason)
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
    inspection_form = InspectionForm(request.POST, optional=True)
    # Both run, so a bad message and a bad inspection time are shown together.
    if not all([form.is_valid(), inspection_form.is_valid()]):
        return _render_ad_detail(request, ad, application_form=form, inspection_form=inspection_form, status=400)
    inspection_at = inspection_form.cleaned_data["scheduled_at"]
    try:
        with transaction.atomic():
            Application.objects.create(
                ad=ad, master=request.user, message=form.cleaned_data["message"],
                wants_more_images=form.cleaned_data["wants_more_images"],
                inspection_at=inspection_at,
                inspection_status=Application.Inspection.PROPOSED if inspection_at else "",
            )
    except IntegrityError:  # párhuzamos dupla kattintás
        messages.error(request, _("Erre a hirdetésre már jelentkeztél."))
    else:
        messages.success(request, _("Jelentkeztél a hirdetésre."))
    return redirect("listings:ad_detail", pk=ad.pk)


# --- Helyszíni megtekintés (US-8): a mester időpontot javasol, a hirdető elfogadja vagy elutasítja ---------------

@role_required(Role.MASTER)
@require_POST
def propose_inspection(request, pk):
    """The master proposes a (new) time for the on-site look; it replaces an unanswered or rejected proposal."""
    ad = get_object_or_404(Ad, pk=pk)
    form = InspectionForm(request.POST)
    if not form.is_valid():
        return _render_ad_detail(request, ad, inspection_form=form, status=400)
    with transaction.atomic():
        # Locked: the owner's answer arriving at the same moment cannot be overwritten by this save.
        application = get_object_or_404(
            Application.objects.select_for_update(of=("self",)).select_related("ad"), ad=ad, master=request.user,
        )
        if not application.ad.accepts_applications:
            messages.error(request, _("Erre a hirdetésre már nem javasolhatsz időpontot."))
            return redirect("listings:ad_detail", pk=ad.pk)
        try:
            application.propose_inspection(form.cleaned_data["scheduled_at"])
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            application.save(update_fields=["inspection_at", "inspection_status"])
            messages.success(request, _("Elküldted a megtekintés időpontját a hirdetőnek."))
    return redirect("listings:ad_detail", pk=ad.pk)


@role_required(Role.USER)
@require_POST
def answer_inspection(request, pk, application_pk):
    """The owner accepts (accept=1) or rejects (accept=0) the proposed time."""
    ad = get_object_or_404(Ad, pk=pk, owner=request.user)
    accept = request.POST.get("accept")
    if accept not in ("0", "1"):
        messages.error(request, _("Ismeretlen válasz."))
        return redirect("listings:ad_detail", pk=ad.pk)
    with transaction.atomic():
        application = get_object_or_404(
            Application.objects.select_for_update(of=("self",)).select_related("ad", "master"), pk=application_pk, ad=ad,
        )
        if not application.ad.accepts_applications:
            messages.error(request, _("Lezárt vagy visszavont hirdetésnél már nem válaszolhatsz."))
            return redirect("listings:ad_detail", pk=ad.pk)
        try:
            application.answer_inspection(accept == "1")
        except ValidationError as error:
            messages.error(request, error.messages[0])
        else:
            application.save(update_fields=["inspection_status"])
            if accept == "1":
                messages.success(request, _("Elfogadtad a megtekintés időpontját: %(name)s.") % {"name": application.master.name})
            else:
                messages.success(request, _("Elutasítottad a megtekintés időpontját. A mester új időpontot javasolhat."))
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



def _selected_categories(request, categories):
    """?kat= (repeatable, US-2): the chosen trades in the order of `categories`; unknown values are dropped.

    A value is a trade's name (the links) or its id (the filter's checkboxes: the page never shows the Hungarian
    name of a trade in another language, not even in an attribute)."""
    wanted = set(request.GET.getlist("kat"))
    return [category for category in categories if category.name in wanted or str(category.pk) in wanted]


def _nearby_masters_page(request, location_form=None, status=200):
    location = _session_location(request)
    radius = _radius(request, 10)
    categories = list(Category.objects.all())
    selected = _selected_categories(request, categories)
    names = [category.name for category in selected]
    masters = suggestion = None
    if location:
        masters = geo.nearby_masters(location["lat"], location["lng"], radius, names)
        ratings.attach(masters)
        if not masters:
            suggestion = geo.suggest_radius(location["lat"], location["lng"], radius, names)
    form = location_form or LocationForm(initial={"location_text": (location or {}).get("text", "")})
    return render(request, "listings/nearby_masters.html", {
        "location": location, "radius": radius, "radius_choices": (5, 10, 20),
        "masters": masters, "suggestion": suggestion, "location_form": form, "cities": geo.CITIES,
        "categories": categories, "selected_categories": selected, "selected_names": names,
        # The filter as query string ("&kat=A&kat=B"), so the radius and suggestion links keep it.
        "kat_query": "".join(f"&{urlencode({'kat': name})}" for name in names),
        # One trade chosen: the search bar's dropdown shows it, and "Ajánlatot kérek" asks in it.
        "category": names[0] if len(names) == 1 else None,
        "selected_category": selected[0] if len(selected) == 1 else None,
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


# --- Mester -------------------------------------------------------------------------------------

@role_required(Role.MASTER)
def master_profile(request):
    profile = MasterProfile.objects.select_related("company").filter(user=request.user).first()
    if profile is None:
        profile = MasterProfile(user=request.user)
    form = MasterProfileForm(request.POST or None, instance=profile)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("Az adataid elmentve."))
        return redirect("listings:master_profile")
    return render(request, "listings/master_profile.html", {"form": form, "cities": geo.CITIES})


@role_required(Role.USER, Role.MASTER)
def profile(request):
    """US-15: the user's own data (name, phone, e-mail, address, picture); a master also edits the data of the
    profile card (trades, qualification, introduction, where they work, available or not) on the same page."""
    # A fresh copy, not request.user: a refused form must not change the name or picture the sidebar shows.
    user = User.objects.get(pk=request.user.pk)
    data, files = (request.POST, request.FILES) if request.method == "POST" else (None, None)
    account_form = AccountProfileForm(data, files, instance=user)
    master_form = None
    if user.role == Role.MASTER:
        master = MasterProfile.objects.select_related("company").filter(user=user).first() or MasterProfile(user=user)
        master_form = MasterProfileForm(data, instance=master, prefix="mester")
    if request.method == "POST":
        forms_ok = [account_form.is_valid(), master_form.is_valid() if master_form else True]
        if all(forms_ok):
            with transaction.atomic():
                account_form.save()
                if master_form:
                    master_form.save()
            messages.success(request, _("A profilod elmentve."))
            return redirect("listings:profile")
        messages.error(request, _("Nem sikerült menteni: javítsd a pirossal jelölt mezőket."))
    return render(request, "listings/profile.html", {
        "account_form": account_form, "master_form": master_form, "profile_user": user, "cities": geo.CITIES,
    }, status=400 if request.method == "POST" else 200)


@login_required
def master_detail(request, pk):
    """US-6: a master's profile card (picture, name, trades, qualification, introduction, where they work, the
    company, the reference pictures). Reached from the nearby masters list, the map and the applicants."""
    profile = get_object_or_404(
        MasterProfile.objects.select_related("user", "company__user").prefetch_related("professions"),
        user_id=pk, user__role=Role.MASTER, user__is_active=True,
    )
    company = profile.company if profile.company and _company_is_public(profile.company) else None
    # US-6 "Korábbi munkák": the master's closed jobs with the photos of the finished work (US-4) and the ad's
    # pictures, the newest first; jobs migrated from old ads have no closed_at, they go last.
    past_jobs = (Job.objects.filter(master=profile.user, status=Job.Status.DONE)
                 .select_related("ad__category", "rating").prefetch_related("ad__images", "photos")
                 .order_by(F("closed_at").desc(nulls_last=True), "-pk"))
    return render(request, "listings/master_detail.html", {
        "profile": profile, "master": profile.user, "company": company,
        "references": profile.user.reference_images.all(), "past_jobs": past_jobs,
        "rating": ratings.summary(profile.user), "latest_ratings": ratings.latest(profile.user),
    })


def _company_is_public(company):
    return company.status == CompanyStatus.APPROVED and company.user.is_active


@login_required
def company_detail(request, pk):
    """US-6: a company's page with its masters (each links to the master's profile card)."""
    company = get_object_or_404(Company.objects.select_related("user"), pk=pk)
    if not _company_is_public(company):
        raise Http404
    masters = (company.masters.filter(user__is_active=True, user__role=Role.MASTER)
               .select_related("user").prefetch_related("professions").order_by("user__name", "pk"))
    return render(request, "listings/company_detail.html", {"company": company, "masters": masters})


def _master_places(profile):
    """A bejelentkezett mester helyszínei (lásd geo.master_places)."""
    return geo.master_places(profile, geo.active_services([profile.user_id]).get(profile.user_id, []))


@role_required(Role.MASTER)
def master_ads(request):
    """A mester nyitott hirdetései a szakmáiban és a szolgáltatásai kategóriáiban, a legközelebbi elöl.

    ?r= körzet (km), ?kat= a mester egyik szakmájának neve. Az ads None, ha nincs szakmája vagy helye.
    """
    profile = MasterProfile.objects.filter(user=request.user).prefetch_related("professions").first()
    places = _master_places(profile) if profile else []
    radius = _radius(request, 20)
    category = request.GET.get("kat") or None
    ads = geo.nearby_open_ads([p for p in places if category in (None, p[0].name)], radius) if places else None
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


def _status_filter(request, filters, queryset):
    """?allapot=<key> of `filters` ({key: (label, status or None for all)}); an unknown key means "all".
    Returns the filtered queryset and the tabs' context (selected key, (key, label) pairs)."""
    selected = request.GET.get("allapot", "all")
    if selected not in filters:
        selected = "all"
    if status := filters[selected][1]:
        queryset = queryset.filter(status=status)
    return queryset, {"selected": selected, "filters": [(key, label) for key, (label, __) in filters.items()]}


JOB_FILTERS = {
    "assigned": (gettext_lazy("Elvállalva"), Job.Status.ASSIGNED),
    "in_progress": (gettext_lazy("Folyamatban"), Job.Status.IN_PROGRESS),
    "closed": (gettext_lazy("Lezárva"), Job.Status.DONE),
    "all": (gettext_lazy("Mind"), None),
}


@role_required(Role.MASTER)
def my_jobs(request):
    jobs, tabs = _status_filter(
        request, JOB_FILTERS, Job.objects.filter(master=request.user).select_related("ad__owner", "ad__category"),
    )
    return render(request, "listings/my_jobs.html", {"jobs": jobs, **tabs})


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
@require_POST
def job_photos(request, pk):
    """US-4: the job's master uploads photos of the finished work (at least one) while the job is in progress."""
    with transaction.atomic():
        # Locked, like job_start: an owner closing the ad (or complaining) at the same moment is seen here.
        job = get_object_or_404(Job.objects.select_for_update(), pk=pk, master=request.user)
        if not job.can_upload_photos:
            messages.error(request, _("Fotót csak folyamatban lévő munkához tölthetsz fel."))
            return redirect("listings:ad_detail", pk=job.ad_id)
        form = JobPhotosForm(request.POST, request.FILES, job=job)
        if form.is_valid():
            count = len(form.save())
            messages.success(request, ngettext("A fotó feltöltve.", "%(count)d fotó feltöltve.", count)
                             % {"count": count})
            return redirect(reverse("listings:ad_detail", args=[job.ad_id]) + "#fotok")
    ad = Ad.objects.select_related("owner", "category", "chosen_master").get(pk=job.ad_id)
    return _render_ad_detail(request, ad, photo_form=form, status=400)


@login_required
@require_POST
def job_confirm(request, pk):
    """US-4: the job's master or the ad's owner presses "Kész". The job is done once both have; the first one's
    confirmation is e-mailed to the other side. Pressing it again changes nothing."""
    job = get_object_or_404(Job.objects.select_related("ad__owner", "master"), pk=pk)
    if request.user.pk not in (job.master_id, job.ad.owner_id):
        raise PermissionDenied
    next_url = request.POST.get("next")
    if not (next_url and url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure())):
        next_url = reverse("listings:ad_detail", args=[job.ad_id])
    try:
        result = job.confirm(request.user)
    except ValidationError as error:
        messages.error(request, error.messages[0])
        if request.user.pk == job.master_id and job.status == Job.Status.IN_PROGRESS:
            return redirect(reverse("listings:ad_detail", args=[job.ad_id]) + "#fotok")  # the missing photo
        return redirect(next_url)
    if result == Job.CLOSED:
        messages.success(request, _("Mindketten igazoltátok: a munka lezárva."))
    elif result == Job.CONFIRMED:
        emails.send_job_confirmed_email(request, job, request.user)
        messages.success(request, _("Igazoltad, hogy kész a munka. Ha a másik fél is igazolja, lezárul."))
    else:
        messages.info(request, _("Ezt a munkát már igazoltad."))
    return redirect(next_url)


@role_required(Role.USER)
def rate_job(request, pk):
    """US-3: the ad's owner rates the finished job (stars and an optional comment), and may change it for 48 hours."""
    job = get_object_or_404(Job.objects.select_related("ad__owner", "master"), pk=pk, ad__owner=request.user)
    ad_page = redirect("listings:ad_detail", pk=job.ad_id)
    if job.status != Job.Status.DONE:
        messages.error(request, _("Csak lezárt munkát lehet értékelni."))
        return ad_page
    with transaction.atomic():
        # Locked, so an edit cannot bring back a rating the support is deleting at the same moment.
        rating = Rating.objects.select_for_update().filter(job=job).first()
        if rating is not None and not rating.is_editable():
            messages.error(request, _("Az értékelést az elküldése után csak 48 óráig lehet módosítani."))
            return ad_page
        form = RatingForm(request.POST if request.method == "POST" else None,
                          instance=rating or Rating(job=job, author=request.user))
        if request.method == "POST" and form.is_valid():
            try:
                with transaction.atomic():
                    form.save()
            except IntegrityError:  # parallel double click: the first one is saved
                messages.info(request, _("Ezt a munkát már értékelted."))
            else:
                messages.success(request, _("Az értékelésed módosítva.") if rating else _("Köszönjük az értékelést!"))
            return ad_page
    return render(request, "listings/rate_job.html", {"form": form, "job": job, "rating": rating,
                                                      "comment_max": Rating.COMMENT_MAX})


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
        conflicts, inspection_conflicts, confirm_value = [], [], ""
        if request.method == "POST" and form.is_valid():
            new_time = form.cleaned_data["scheduled_at"]
            # Saving the time it already has changes nothing, so there is nothing to warn about (two jobs may
            # already share the hour from an earlier, confirmed move).
            if new_time != job.scheduled_at:
                conflicts = schedule.conflicting_jobs(job, new_time)
                inspection_conflicts = schedule.conflicting_inspections(job, new_time)
            # A conflict is only a warning: the second button ("Mentés mégis") sends the exact time it warned about
            # in confirm_conflict, and that saves. A master who changes the time after the warning is warned again.
            confirm_value = new_time.isoformat()
            if not (conflicts or inspection_conflicts) or request.POST.get("confirm_conflict") == confirm_value:
                old_time = job.scheduled_at
                if old_time != new_time:
                    job.scheduled_at = new_time
                    job.save(update_fields=["scheduled_at"])
                    if old_time is not None:  # the first time is not a move: nobody is told
                        emails.send_job_rescheduled_email(request, job, old_time)
                messages.success(request, _("Az időpont elmentve."))
                return redirect("listings:my_jobs")
    status = 400 if request.method == "POST" and not (conflicts or inspection_conflicts) else 200
    context = {"job": job, "form": form, "conflicts": conflicts, "inspection_conflicts": inspection_conflicts,
               "confirm_value": confirm_value}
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


# --- Mester: referenciaképek (US-6) ------------------------------------------------------------------------------

@role_required(Role.MASTER)
def reference_list(request):
    """The master's own reference pictures: upload one (with a short caption), see them, delete them."""
    form = ReferenceImageForm(request.POST or None, request.FILES or None, master=request.user)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, _("A referenciakép feltöltve."))
        return redirect("listings:reference_list")
    references = ReferenceImage.objects.filter(master=request.user)
    return render(request, "listings/reference_list.html", {
        "form": form, "references": references, "max_count": ReferenceImage.MAX_COUNT,
    }, status=400 if request.method == "POST" else 200)


@role_required(Role.MASTER)
@require_POST
def reference_delete(request, pk):
    # Only the master's own picture: another master's is a 404, as if it did not exist.
    reference = get_object_or_404(ReferenceImage, pk=pk, master=request.user)
    audit.delete_with_log(request.user, reference, audit.OWN_DELETION)
    messages.success(request, _("A referenciakép törölve."))
    return redirect("listings:reference_list")


# --- Jelentés és moderálás: az 1. sprint utáni tartalmak (US-12, listings.moderation) -----------------------------

def _content(kind_slug, pk):
    kind = moderation.KINDS.get(kind_slug)
    if kind is None:
        raise Http404
    return kind, get_object_or_404(kind.queryset(), pk=pk)


def _next_url(request, default):
    """?next= (the page the report button was on), if it is on this site; otherwise where the content is seen."""
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(next_url, {request.get_host()}, request.is_secure()):
        return next_url
    return default


@login_required
def report_content(request, kind, pk):
    """A rating, a service, a profile or reference picture or a job photo is reported (POST); GET shows the form."""
    kind, obj = _content(kind, pk)
    if not kind.can_report(request.user, obj):
        raise PermissionDenied
    next_url = _next_url(request, kind.page_url(obj))
    form = ContentReportForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            with transaction.atomic():
                Report.objects.create(reporter=request.user, reason=form.cleaned_data["reason"], **{kind.field: obj})
        except IntegrityError:  # ugyanazt már jelentette (adatbázis-szabály)
            messages.error(request, _("Ezt már jelentetted, az ügyfélszolgálat hamarosan megnézi."))
        else:
            messages.success(request, _("Köszönjük! A jelentést továbbítottuk az ügyfélszolgálatnak."))
        return redirect(next_url)
    return render(request, "listings/report_content.html", {
        "item": kind.preview(obj), "form": form, "next": next_url,
        "already_reported": moderation.reports_of(kind, obj).filter(reporter=request.user).exists(),
    }, status=400 if request.method == "POST" else 200)


@role_required(Role.SUPPORT)
def moderate_content(request, kind, pk):
    """The support deletes the content with a reason: logged, and its author gets an e-mail."""
    kind, obj = _content(kind, pk)
    form = ContentModerationForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        moderation.delete(kind, obj, request.user, form.cleaned_data["reason"])
        messages.success(request, _("A tartalom törölve, a szerzője e-mailt kapott, a törlés bekerült a naplóba."))
        return redirect("listings:report_list")
    return render(request, "listings/moderate_content.html", {
        "item": kind.preview(obj), "form": form, "reports": moderation.reports_of(kind, obj),
    }, status=400 if request.method == "POST" else 200)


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
    ads, tabs = _status_filter(
        request, AD_FILTERS,
        Ad.objects.select_related("owner", "category").annotate(application_count=Count("applications")),
    )
    return render(request, "listings/all_ads.html", {"ads": ads, **tabs})


@role_required(Role.SUPPORT)
@require_GET
def report_list(request):
    reports = list(Report.objects.select_related(*moderation.REPORT_RELATED))
    for report in reports:
        report.item = moderation.report_item(report)
    return render(request, "listings/report_list.html", {"reports": reports})
