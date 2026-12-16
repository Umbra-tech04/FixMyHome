"""E-mails of the listings app: plain text in the recipient's language (User.language), rendered from
templates/listings/email/ (same shape as accounts/emails.py)."""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import translation

logger = logging.getLogger(__name__)


def _render(template, **context):
    """The (subject, body) of one e-mail. The subject is collapsed to one line, so a new line in an ad title cannot
    become a second header."""
    context["site_name"] = settings.SITE_NAME
    subject = " ".join(render_to_string(f"listings/email/{template}_subject.txt", context).split())
    return subject, render_to_string(f"listings/email/{template}_body.txt", context)


def _deliver(template, user, subject, body):
    """Send one e-mail; a delivery failure is logged (without address or text) instead of breaking the page."""
    try:
        send_mail(subject, body, None, [user.email])
    except Exception as error:  # noqa: BLE001 - runs in on_commit, after the move is saved: nothing may become a 500
        # Not only SMTP errors: a bad mail configuration or a header error would otherwise surface as a 500 for a
        # move that is already saved. Only the exception type is logged: e.g. SMTPRecipientsRefused would print the
        # address.
        logger.error("Could not send the %s e-mail (user id %s): %s", template, user.pk, type(error).__name__)


def send_job_rescheduled_email(request, job, old_time):
    """Tell the ad's owner that the master moved the job from `old_time` to job.scheduled_at.

    Only the title, the master's name, the two times and a link go in: no phone number or other contact data.
    Nothing goes to an inactive account. The e-mail is built now (the request is at hand for the absolute link)
    and sent when the surrounding transaction commits, so a rolled-back move tells nobody.
    """
    owner = job.ad.owner
    if not owner.is_active:
        return
    with translation.override(owner.language):  # the owner's language, not the one of the master who moved it
        subject, body = _render(
            "job_rescheduled", user=owner, ad=job.ad, master_name=job.master.name, old_time=old_time,
            new_time=job.scheduled_at,
            # Same as the verification link: built from the (ALLOWED_HOSTS-checked) host of the request.
            ad_url=request.build_absolute_uri(reverse("listings:ad_detail", args=[job.ad_id])),
        )
    transaction.on_commit(lambda: _deliver("job_rescheduled", owner, subject, body))


def send_offer_request_email(request, master, ad):
    if not master.is_active:
        return
    with translation.override(master.language):
        subject, body = _render(
            "offer_request", user=master, ad=ad, customer_name=ad.owner.name,
            ad_url=request.build_absolute_uri(reverse("listings:ad_detail", args=[ad.pk])),
        )
    transaction.on_commit(lambda: _deliver("offer_request", master, subject, body))


def send_job_confirmed_email(request, job, confirmed_by):
    """US-4: `confirmed_by` (the job's master or the ad's owner) confirmed first that the work is done; ask the
    other side to confirm too. Sent once, for the first confirmation only (Job.confirm returned CONFIRMED), in the
    recipient's language, after the transaction commits; nothing goes to an inactive account."""
    recipient = job.ad.owner if confirmed_by.pk == job.master_id else job.master
    if not recipient.is_active:
        return
    with translation.override(recipient.language):
        subject, body = _render(
            "job_confirmed", user=recipient, ad=job.ad, confirmed_by_name=confirmed_by.name,
            by_master=confirmed_by.pk == job.master_id,
            ad_url=request.build_absolute_uri(reverse("listings:ad_detail", args=[job.ad_id]) + "#igazolas"),
        )
    transaction.on_commit(lambda: _deliver("job_confirmed", recipient, subject, body))


def send_content_deleted_email(author, kind, summary, reason):
    """US-12: tell the author that the support deleted their content (`kind`: what it was, a lazy label such as the
    model's verbose_name; `summary`: its title or text), with the support's reason.

    In the author's language; nothing goes to an inactive account. Sent when the deletion commits."""
    if author is None or not author.is_active:
        return
    with translation.override(author.language):
        subject, body = _render("content_deleted", user=author, kind=str(kind), summary=summary, reason=reason)
    transaction.on_commit(lambda: _deliver("content_deleted", author, subject, body))
