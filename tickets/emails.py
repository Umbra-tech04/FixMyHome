from django.db import transaction
from django.urls import reverse
from django.utils import translation

from listings.emails import _deliver, _render
from tickets.models import Decision


def send_complaint_email(request, job, ticket):
    master = job.master
    if not master.is_active:
        return
    with translation.override(master.language):
        subject, body = _render(
            "complaint", user=master, ad=job.ad, customer_name=job.ad.owner.name, complaint=ticket.description,
            ad_url=request.build_absolute_uri(reverse("listings:ad_detail", args=[job.ad_id])),
        )
    transaction.on_commit(lambda: _deliver("complaint", master, subject, body))


def send_ticket_reply_email(request, ticket, message):
    author = ticket.author
    if not author.is_active:
        return
    with translation.override(author.language):
        subject, body = _render(
            "ticket_reply", user=author, ticket=ticket, reply=message.body,
            ticket_url=request.build_absolute_uri(reverse("tickets:ticket_detail", args=[ticket.pk])),
        )
    transaction.on_commit(lambda: _deliver("ticket_reply", author, subject, body))


def send_dispute_decision_emails(request, job, decision):
    """Tell both sides (the ad's owner and the master) what the support decided, with the reason. Each in their
    own language; nothing to an inactive account; sent when the surrounding transaction commits."""
    ad_url = request.build_absolute_uri(reverse("listings:ad_detail", args=[job.ad_id]))
    for user, is_master in ((job.ad.owner, False), (job.master, True)):
        if not user.is_active:
            continue
        with translation.override(user.language):
            subject, body = _render(
                "dispute_decision", user=user, ad=job.ad, closed=decision.decision == Decision.CLOSE,
                is_master=is_master, reason=decision.reason, ad_url=ad_url,
            )
        transaction.on_commit(lambda user=user, subject=subject, body=body:
                              _deliver("dispute_decision", user, subject, body))
