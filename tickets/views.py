from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _, gettext_lazy, override
from django.views.decorators.http import require_GET, require_POST

from accounts.models import Role
from accounts.permissions import role_required
from listings.models import Ad, Job
from tickets import emails
from tickets.forms import ComplaintForm, DisputeDecisionForm, TicketForm, TicketMessageForm, TicketStatusForm
from tickets.models import Ticket

SENDER_ROLES = (Role.USER, Role.MASTER, Role.COMPANY)


def _visible_ticket(request, pk):
    ticket = get_object_or_404(Ticket.objects.select_related("author", "job__ad"), pk=pk)
    if ticket.author_id != request.user.pk and request.user.role != Role.SUPPORT:
        raise Http404
    return ticket


@role_required(*SENDER_ROLES)
def ticket_create(request):
    form = TicketForm(request.POST or None, request.FILES or None, author=request.user)
    if request.method == "POST" and form.is_valid():
        ticket = form.save()
        messages.success(request, _("Elküldtük a hibajegyet az ügyfélszolgálatnak. A válaszokat itt látod."))
        return redirect("tickets:ticket_detail", pk=ticket.pk)
    return render(request, "tickets/ticket_form.html", {"form": form},
                  status=400 if request.method == "POST" else 200)


@role_required(*SENDER_ROLES)
@require_GET
def my_tickets(request):
    tickets = (Ticket.objects.filter(author=request.user).select_related("job__ad")
               .annotate(reply_count=Count("messages", filter=~Q(messages__author=request.user)))
               .order_by("-created_at", "-pk"))
    return render(request, "tickets/my_tickets.html", {"tickets": tickets})


def _render_detail(request, ticket, message_form=None, status_form=None, decision_form=None, status=200):
    is_sender = ticket.author_id == request.user.pk
    can_write = (is_sender or request.user.role == Role.SUPPORT) and ticket.status != Ticket.Status.CLOSED
    context = {
        "ticket": ticket,
        "is_sender": is_sender,
        "ticket_messages": ticket.messages.select_related("author"),
        "history": ticket.status_changes.select_related("changed_by"),
        "decisions": ticket.dispute_decisions.select_related("decided_by"),
        "message_form": (message_form or TicketMessageForm()) if can_write else None,
    }
    if request.user.role == Role.SUPPORT:
        context["status_form"] = status_form or TicketStatusForm(ticket=ticket)
        if ticket.job_id and ticket.job.status == Job.Status.DISPUTED:
            context["decision_form"] = decision_form or DisputeDecisionForm()
    return render(request, "tickets/ticket_detail.html", context, status=status)


@role_required(*SENDER_ROLES, Role.SUPPORT)
@require_GET
def ticket_detail(request, pk):
    return _render_detail(request, _visible_ticket(request, pk))


@role_required(*SENDER_ROLES, Role.SUPPORT)
@require_POST
def ticket_message(request, pk):
    ticket = _visible_ticket(request, pk)
    if ticket.status == Ticket.Status.CLOSED:
        messages.error(request, _("Lezárt hibajegyre nem írhatsz. Ha a gond megmaradt, küldj új hibajegyet."))
        return redirect("tickets:ticket_detail", pk=ticket.pk)
    form = TicketMessageForm(request.POST)
    if not form.is_valid():
        return _render_detail(request, ticket, message_form=form, status=400)
    form.instance.ticket, form.instance.author = ticket, request.user
    with transaction.atomic():
        message = form.save()
        ticket.save(update_fields=["updated_at"])
        if request.user.role == Role.SUPPORT:
            emails.send_ticket_reply_email(request, ticket, message)
    messages.success(request, _("Az üzenetet elküldtük."))
    return redirect("tickets:ticket_detail", pk=ticket.pk)


def _complaint_subject(ad):
    with override(None):
        return (_("Panasz: %(title)s") % {"title": ad.title})[:Ticket._meta.get_field("subject").max_length]


@role_required(Role.USER)
def complain(request, pk):
    ad = get_object_or_404(Ad, pk=pk, owner=request.user)
    job = Job.objects.filter(ad=ad).select_related("master").first()
    if job is None or not job.can_complain:
        messages.error(request, _("Erre a munkára most nem tehetsz panaszt."))
        return redirect("listings:ad_detail", pk=ad.pk)
    form = ComplaintForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            job = Job.objects.select_for_update().select_related("master").get(pk=job.pk)
            if not job.can_complain:
                messages.error(request, _("Erre a munkára most nem tehetsz panaszt."))
                return redirect("listings:ad_detail", pk=ad.pk)
            job.dispute()
            form.instance.author, form.instance.job, form.instance.subject = request.user, job, _complaint_subject(ad)
            ticket = form.save()
            emails.send_complaint_email(request, job, ticket)
        messages.success(request, _("A panaszodat továbbítottuk az ügyfélszolgálatnak. Amíg nem döntenek, a munka nem zárható le."))
        return redirect("listings:ad_detail", pk=ad.pk)
    return render(request, "tickets/complaint_form.html", {"form": form, "ad": ad, "job": job},
                  status=400 if request.method == "POST" else 200)


SUPPORT_FILTERS = {
    "all": (gettext_lazy("Mind"), None),
    **{status.value: (status.label, status.value) for status in Ticket.Status},
}
SUPPORT_ORDERS = {
    "uj": (gettext_lazy("Legújabb elöl"), ("-created_at", "-pk")),
    "regi": (gettext_lazy("Legrégebbi elöl"), ("created_at", "pk")),
}


@role_required(Role.SUPPORT)
@require_GET
def support_tickets(request):
    selected = request.GET.get("allapot", "all")
    if selected not in SUPPORT_FILTERS:
        selected = "all"
    order = request.GET.get("rendezes", "uj")
    if order not in SUPPORT_ORDERS:
        order = "uj"
    tickets = Ticket.objects.select_related("author", "job__ad").order_by(*SUPPORT_ORDERS[order][1])
    if status := SUPPORT_FILTERS[selected][1]:
        tickets = tickets.filter(status=status)
    counts = dict(Ticket.objects.values_list("status").annotate(n=Count("pk")))
    filters = [(key, label, sum(counts.values()) if value is None else counts.get(value, 0))
               for key, (label, value) in SUPPORT_FILTERS.items()]
    return render(request, "tickets/support_tickets.html", {
        "tickets": tickets, "filters": filters, "selected": selected, "order": order,
        "orders": [(key, label) for key, (label, __) in SUPPORT_ORDERS.items()],
    })


@role_required(Role.SUPPORT)
@require_POST
def ticket_status(request, pk):
    with transaction.atomic():
        ticket = get_object_or_404(Ticket.objects.select_for_update(of=("self",)).select_related("author", "job__ad"),
                                   pk=pk)
        form = TicketStatusForm(request.POST, ticket=ticket)
        if not form.is_valid():
            return _render_detail(request, ticket, status_form=form, status=400)
        try:
            ticket.change_status(form.cleaned_data["status"], request.user, form.cleaned_data["reason"])
        except ValidationError as error:
            form.add_error(None, error)
            return _render_detail(request, ticket, status_form=form, status=400)
    messages.success(request, _("A hibajegy állapota: %(status)s.") % {"status": ticket.get_status_display()})
    return redirect("tickets:ticket_detail", pk=ticket.pk)


@role_required(Role.SUPPORT)
@require_POST
def ticket_dispute_decision(request, pk):
    with transaction.atomic():
        ticket = get_object_or_404(Ticket.objects.select_for_update(of=("self",)).select_related("author", "job__ad"),
                                   pk=pk)
        form = DisputeDecisionForm(request.POST)
        if not form.is_valid():
            return _render_detail(request, ticket, decision_form=form, status=400)
        try:
            record = ticket.decide_dispute(form.cleaned_data["decision"], request.user, form.cleaned_data["reason"])
        except ValidationError as error:
            form.add_error(None, error)
            return _render_detail(request, ticket, decision_form=form, status=400)
        job = Job.objects.select_related("ad__owner", "master").get(pk=ticket.job_id)
        emails.send_dispute_decision_emails(request, job, record)
    messages.success(request, _("A döntést rögzítettük, a hirdető és a mester e-mailt kap róla."))
    return redirect("tickets:ticket_detail", pk=ticket.pk)
