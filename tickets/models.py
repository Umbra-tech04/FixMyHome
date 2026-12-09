from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils.translation import gettext_lazy as _

from config.db_constraints import not_empty, one_of
from listings.models import shrink_image, validate_image_upload


class TicketStatus(models.TextChoices):
    NEW = "new", _("Új")
    IN_PROGRESS = "in_progress", _("Folyamatban")
    CLOSED = "closed", _("Lezárva")


class Ticket(models.Model):
    Status = TicketStatus
    TRANSITIONS = {
        Status.NEW: {Status.IN_PROGRESS},
        Status.IN_PROGRESS: {Status.CLOSED},
        Status.CLOSED: {Status.IN_PROGRESS},
    }
    BADGE_CLASSES = {
        Status.NEW: "badge-open",
        Status.IN_PROGRESS: "badge-progress",
        Status.CLOSED: "badge-closed",
    }

    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="tickets",
                               verbose_name=_("küldte"))
    job = models.ForeignKey("listings.Job", null=True, blank=True, on_delete=models.SET_NULL, related_name="tickets",
                            verbose_name=_("munka"))
    subject = models.CharField(_("tárgy"), max_length=150)
    description = models.TextField(_("leírás"))
    image = models.ImageField(_("kép"), upload_to="tickets/", blank=True, validators=[validate_image_upload])
    status = models.CharField(_("állapot"), max_length=20, choices=Status.choices, default=Status.NEW)
    created_at = models.DateTimeField(_("beküldve"), auto_now_add=True)
    updated_at = models.DateTimeField(_("módosítva"), auto_now=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            one_of("status", TicketStatus, "tickets_ticket_status_valid", _("Érvénytelen állapot.")),
            not_empty("subject", "tickets_ticket_subject_not_empty", _("A tárgy nem lehet üres.")),
            not_empty("description", "tickets_ticket_description_not_empty", _("A leírás nem lehet üres.")),
        ]
        indexes = [models.Index(fields=["status", "-created_at"], name="ticket_status_created_idx")]
        verbose_name = _("hibajegy")
        verbose_name_plural = _("hibajegyek")

    def __str__(self):
        return f"#{self.pk} {self.subject}"

    def save(self, *args, **kwargs):
        if self.image and not self.image._committed:
            self.image = shrink_image(self.image)
        super().save(*args, **kwargs)

    @property
    def badge_class(self):
        return self.BADGE_CLASSES[self.status]

    def can_transition_to(self, status):
        return status in self.TRANSITIONS.get(self.status, ())

    @property
    def next_statuses(self):
        return [status for status in self.Status if self.can_transition_to(status)]

    def is_reopen(self, status):
        return self.status == self.Status.CLOSED and status == self.Status.IN_PROGRESS

    def change_status(self, status, by, reason=""):
        reason = reason.strip()
        if not self.can_transition_to(status):
            target = dict(self.Status.choices).get(status, status)
            raise ValidationError(_("Ez az állapotváltás nem lehetséges: %(current)s → %(target)s.")
                                  % {"current": self.get_status_display(), "target": target})
        if self.is_reopen(status) and not reason:
            raise ValidationError(_("A lezárt hibajegy újranyitásához add meg az okát."), code="reason_required")
        with transaction.atomic():
            old = self.status
            self.status = status
            self.save(update_fields=["status", "updated_at"])
            return TicketStatusChange.objects.create(ticket=self, old_status=old, new_status=status, changed_by=by,
                                                     reason=reason)


class TicketMessage(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="messages", verbose_name=_("hibajegy"))
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name="+", verbose_name=_("írta"))
    body = models.TextField(_("üzenet"))
    created_at = models.DateTimeField(_("mikor"), auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [not_empty("body", "tickets_ticketmessage_body_not_empty", _("Az üzenet nem lehet üres."))]
        verbose_name = _("hibajegy-üzenet")
        verbose_name_plural = _("hibajegy-üzenetek")

    def __str__(self):
        return f"{self.ticket}: {self.body[:40]}"


class TicketStatusChange(models.Model):
    ticket = models.ForeignKey(Ticket, on_delete=models.CASCADE, related_name="status_changes",
                               verbose_name=_("hibajegy"))
    old_status = models.CharField(_("régi állapot"), max_length=20, choices=TicketStatus.choices)
    new_status = models.CharField(_("új állapot"), max_length=20, choices=TicketStatus.choices)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+", verbose_name=_("módosította"))
    reason = models.TextField(_("indoklás"), blank=True)
    created_at = models.DateTimeField(_("mikor"), auto_now_add=True)

    class Meta:
        ordering = ["created_at", "pk"]
        constraints = [
            one_of("old_status", TicketStatus, "tickets_statuschange_old_status_valid", _("Érvénytelen állapot.")),
            one_of("new_status", TicketStatus, "tickets_statuschange_new_status_valid", _("Érvénytelen állapot.")),
            models.CheckConstraint(
                condition=~models.Q(old_status=models.F("new_status")),
                name="tickets_statuschange_changes_status",
                violation_error_message=_("Az új állapot nem lehet ugyanaz, mint a régi."),
            ),
        ]
        verbose_name = _("állapotváltás")
        verbose_name_plural = _("állapotváltások")

    def __str__(self):
        return f"{self.ticket}: {self.get_old_status_display()} → {self.get_new_status_display()}"

    @property
    def is_reopen(self):
        return self.old_status == TicketStatus.CLOSED


@receiver(post_delete, sender=Ticket)
def delete_ticket_image(sender, instance, **kwargs):
    if instance.image:
        transaction.on_commit(lambda: instance.image.delete(save=False))
