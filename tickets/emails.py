from django.db import transaction
from django.urls import reverse
from django.utils import translation

from listings.emails import _deliver, _render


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
