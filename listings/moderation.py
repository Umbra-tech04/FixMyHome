"""Reporting and deleting the content that came after sprint 1 (US-12, #88): ratings, services, profile pictures,
reference pictures and the photos of the finished work.

The ads and their images keep their own flow on the ad page (views.report_ad, views.moderate); everything else goes
through one report page and one moderation page, driven by the KINDS below. Each kind says which Report field points
at it, who wrote it (the e-mail goes to them, they cannot report it), who can see it (only they can report it) and
how it is shown on the report and moderation pages and in the support's report list.
"""

from dataclasses import dataclass
from typing import Callable

from django.db import transaction
from django.db.models import QuerySet
from django.urls import reverse
from django.utils.text import Truncator
from django.utils.translation import gettext_lazy as _

from accounts.models import Role, User
from listings import audit, emails
from listings.models import Job, JobPhoto, Rating, ReferenceImage, Report, ServiceListing


def _public_master(user):
    """The master has a public profile card (views.master_detail): what is on it, every logged-in user sees."""
    return user.is_active and user.role == Role.MASTER and hasattr(user, "master_profile")


def _stars(rating):
    return "★" * rating.stars + "☆" * (Rating.MAX_STARS - rating.stars)


@dataclass(frozen=True)
class Kind:
    slug: str                                  # in the URL: /jelentes/<slug>/<pk>/, /moderalas/<slug>/<pk>/
    field: str                                 # the Report field that points at it
    label: object                              # what it is ("értékelés"), lazy
    queryset: Callable[[], QuerySet]
    author: Callable[[object], User]
    can_view: Callable[[User, object], bool]   # the viewer sees it somewhere in the app
    page_url: Callable[[object], str]          # where it is seen (back link after a report)
    title: Callable[[object], str]             # one line: the e-mail, the report list, the log page
    text: Callable[[object], str] = lambda obj: ""
    image: Callable[[object], object] = lambda obj: None

    def can_report(self, user, obj):
        """Whoever sees it, except its author and the support (the support deletes instead)."""
        return user.role != Role.SUPPORT and user.pk != self.author(obj).pk and self.can_view(user, obj)

    def preview(self, obj):
        return {"kind": self, "obj": obj, "title": self.title(obj), "text": self.text(obj), "image": self.image(obj),
                "author": self.author(obj), "page_url": self.page_url(obj)}


def _master_url(user):
    return reverse("listings:master_detail", args=[user.pk])


def _job_photo_visible(user, photo):
    """US-4: the ad's owner and the job's master see the photos on the ad page; the photos of a closed job are on the
    master's public profile card too."""
    job = photo.job
    return (user.pk in (job.ad.owner_id, job.master_id)
            or (job.status == Job.Status.DONE and _public_master(job.master)))


def _job_photo_url(photo):
    if photo.job.status == Job.Status.DONE:
        return _master_url(photo.job.master)
    return reverse("listings:ad_detail", args=[photo.job.ad_id]) + "#fotok"


KINDS = {kind.slug: kind for kind in (
    Kind(
        slug="ertekeles", field="rating", label=Rating._meta.verbose_name,
        queryset=lambda: Rating.objects.select_related("job__ad__owner", "job__master__master_profile"),
        author=lambda rating: rating.job.ad.owner,
        can_view=lambda user, rating: _public_master(rating.job.master),
        page_url=lambda rating: _master_url(rating.job.master),
        title=lambda rating: f"{_stars(rating)} {rating.job.ad.title}",
        text=lambda rating: rating.comment,
    ),
    Kind(
        slug="szolgaltatas", field="service", label=ServiceListing._meta.verbose_name,
        queryset=lambda: ServiceListing.objects.select_related("master", "category"),
        author=lambda service: service.master,
        # The active services are on the nearby masters page (customers and the support).
        can_view=lambda user, service: (service.is_active and service.master.is_active
                                        and user.role in (Role.USER, Role.SUPPORT)),
        page_url=lambda service: reverse("listings:nearby_masters"),
        title=lambda service: service.title,
        text=lambda service: service.description,
    ),
    Kind(
        slug="profilkep", field="avatar_user", label=User._meta.get_field("avatar").verbose_name,
        # Only a picture there is: after the deletion the same link is a 404.
        queryset=lambda: User.objects.exclude(avatar="").select_related("master_profile"),
        author=lambda user: user,
        # The masters' pictures are on their public profile card (a customer's picture is only in their own menu).
        can_view=lambda viewer, user: _public_master(user),
        page_url=_master_url,
        title=lambda user: user.name,
        image=lambda user: user.avatar,
    ),
    Kind(
        slug="referenciakep", field="reference", label=ReferenceImage._meta.verbose_name,
        queryset=lambda: ReferenceImage.objects.select_related("master__master_profile"),
        author=lambda reference: reference.master,
        can_view=lambda user, reference: _public_master(reference.master),
        page_url=lambda reference: _master_url(reference.master),
        title=lambda reference: reference.caption,
        image=lambda reference: reference.image,
    ),
    Kind(
        slug="munkafoto", field="job_photo", label=JobPhoto._meta.verbose_name,
        queryset=lambda: JobPhoto.objects.select_related("job__ad", "job__master__master_profile"),
        author=lambda photo: photo.job.master,
        can_view=_job_photo_visible,
        page_url=_job_photo_url,
        title=lambda photo: photo.job.ad.title,
        image=lambda photo: photo.image,
    ),
)}
KINDS_BY_FIELD = {kind.field: kind for kind in KINDS.values()}

# What the report list loads with each report, so the list is one query.
REPORT_RELATED = ("reporter", "ad", "image", "rating__job__ad__owner", "rating__job__master", "service__master",
                  "avatar_user", "reference__master", "job_photo__job__ad", "job_photo__job__master")


def report_item(report):
    """What the support's report list shows about a report: the content and where to handle it."""
    field = report.target_field
    if field in ("ad", "image"):  # the sprint 1 flow: the moderation form on the ad page
        target = report.image.pk if report.image_id else "ad"
        return {
            "label": report._meta.get_field(field).verbose_name, "title": report.ad.title, "text": "",
            "image": report.image.image if report.image_id else None,
            "manage_url": f"{reverse('listings:ad_detail', args=[report.ad_id])}?torles={target}#moderalas",
        }
    kind = KINDS_BY_FIELD[field]
    obj = report.target
    return {"label": kind.label, "title": kind.title(obj), "text": kind.text(obj), "image": kind.image(obj),
            "manage_url": reverse("listings:moderate_content", args=[kind.slug, obj.pk])}


def summary_line(text, length=80):
    return Truncator(" ".join(str(text).split())).chars(length)


@transaction.atomic
def delete(kind, obj, user, reason):
    """The support deletes the content: the deletion (and its reports) goes to the log, the author gets an e-mail."""
    author, summary = kind.author(obj), summary_line(kind.text(obj) or kind.title(obj))
    if kind.field == "avatar_user":
        audit.delete_avatar_with_log(user, obj, reason)
    else:
        audit.delete_with_log(user, obj, reason)
    emails.send_content_deleted_email(author, kind.label, summary, reason)


def reports_of(kind, obj):
    return Report.objects.filter(**{kind.field: obj}).select_related("reporter")
