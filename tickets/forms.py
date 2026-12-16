from django import forms
from django.utils.translation import gettext_lazy as _

from tickets.models import Decision, Ticket, TicketMessage

IMAGE_ACCEPT = "image/jpeg,image/png,image/webp,image/gif"


class TicketForm(forms.ModelForm):
    class Meta:
        model = Ticket
        fields = ["subject", "description", "image"]
        labels = {"subject": _("Tárgy"), "description": _("Mi a gond?"), "image": _("Kép (nem kötelező)")}
        widgets = {
            "subject": forms.TextInput(attrs={"placeholder": _("Pl. Nem kapok e-mailt a jelentkezésekről"),
                                              "maxlength": 150}),
            "description": forms.Textarea(attrs={"rows": 6, "placeholder": _("Írd le, mi történt, és mit vártál.")}),
            "image": forms.ClearableFileInput(attrs={"accept": IMAGE_ACCEPT}),
        }

    def __init__(self, *args, author, **kwargs):
        super().__init__(*args, **kwargs)
        self.instance.author = author

    def clean_subject(self):
        return self.cleaned_data["subject"].strip()

    def clean_description(self):
        return self.cleaned_data["description"].strip()


class ComplaintForm(forms.ModelForm):
    class Meta:
        model = Ticket
        fields = ["description", "image"]
        labels = {"description": _("Mi nem jó a munkával?"), "image": _("Kép (nem kötelező)")}
        widgets = {
            "description": forms.Textarea(attrs={"rows": 6, "placeholder": _("Pl. a csap továbbra is csöpög.")}),
            "image": forms.ClearableFileInput(attrs={"accept": IMAGE_ACCEPT}),
        }

    def clean_description(self):
        return self.cleaned_data["description"].strip()


class TicketMessageForm(forms.ModelForm):
    class Meta:
        model = TicketMessage
        fields = ["body"]
        labels = {"body": _("Üzenet")}
        widgets = {"body": forms.Textarea(attrs={"rows": 3})}

    def clean_body(self):
        body = self.cleaned_data["body"].strip()
        if not body:
            raise forms.ValidationError(_("Írj üzenetet."), code="required")
        return body


class TicketStatusForm(forms.Form):
    status = forms.ChoiceField(label=_("Új állapot"))
    reason = forms.CharField(label=_("Indoklás"), required=False, widget=forms.Textarea(attrs={"rows": 2}),
                             help_text=_("Lezárt hibajegy újranyitásakor kötelező."))

    def __init__(self, *args, ticket, **kwargs):
        super().__init__(*args, **kwargs)
        self.ticket = ticket
        self.fields["status"].choices = [(status.value, status.label) for status in ticket.next_statuses]

    def clean(self):
        cleaned = super().clean()
        status, reason = cleaned.get("status"), cleaned.get("reason", "").strip()
        if status and self.ticket.is_reopen(status) and not reason:
            self.add_error("reason", _("A lezárt hibajegy újranyitásához add meg az okát."))
        cleaned["reason"] = reason
        return cleaned


class DisputeDecisionForm(forms.Form):
    """The two buttons of the support (the value of the pressed one is the decision) and the shared reason."""

    decision = forms.ChoiceField(choices=Decision.choices)
    reason = forms.CharField(label=_("Indoklás"), widget=forms.Textarea(attrs={"rows": 3}),
                             error_messages={"required": _("A döntéshez add meg az indoklást.")})

    def clean_reason(self):
        reason = self.cleaned_data["reason"].strip()
        if not reason:
            raise forms.ValidationError(_("A döntéshez add meg az indoklást."), code="required")
        return reason
