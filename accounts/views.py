from axes.utils import reset as reset_axes_attempts
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.views import PasswordResetConfirmView
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from accounts.emails import (
    send_company_decision_email, send_existing_account_notice, send_password_reset_email, send_verification_email,
)
from accounts.forms import (
    CompanyInvitationForm, CompanyRegistrationForm, CompanyRejectionForm, EmailAddressForm, NewPasswordForm,
    RegistrationForm,
)
from accounts.invitations import ActiveInvitationExists, InvitationDeliveryFailed, issue_company_invitation
from accounts.models import Company, CompanyStatus, Role, User, mark_email_verified
from accounts.permissions import role_required
from accounts.tokens import company_invitation_from_token, user_from_verification_token

VERIFIED_MESSAGE = "Az e-mail-címedet megerősítettük, most már beléphetsz."
PASSWORD_CHANGED_MESSAGE = "Jelszavad megváltozott, most már beléphetsz az új jelszóval."
COMPANY_APPROVAL_MESSAGE = "A belépéshez a cég jóváhagyása is szükséges."


def register(request, company=False):
    if request.user.is_authenticated:
        return redirect("home")
    form_class = CompanyRegistrationForm if company else RegistrationForm
    form = form_class(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user, created = form.save()
        # K3: both branches end in the same redirect, with no message or cookie, so the response does not
        # reveal whether the address already had an account. No login: the e-mailed link comes first.
        if created:
            send_verification_email(request, user)
        else:
            send_existing_account_notice(request, user)
        return redirect("company_verification_sent" if company else "verification_sent")
    template = "accounts/register_company.html" if company else "accounts/register.html"
    return render(request, template, {"form": form})


def verification_sent(request, company=False):
    return render(request, "accounts/verification_sent.html", {"company_registration": company})


def _render_company_reviews(request, invalid_company_id=None, invalid_form=None):
    companies = Company.objects.filter(status=CompanyStatus.PENDING).select_related("user").order_by("pk")
    reviews = [
        (
            company,
            invalid_form if company.pk == invalid_company_id else CompanyRejectionForm(auto_id=f"company_{company.pk}_%s"),
        )
        for company in companies
    ]
    return render(
        request, "accounts/company_review_list.html", {"reviews": reviews},
        status=400 if invalid_company_id is not None else 200,
    )


@role_required(Role.SUPPORT)
@require_safe
def company_review_list(request):
    return _render_company_reviews(request)


def _company_already_reviewed(request, company_id):
    get_object_or_404(Company, pk=company_id)
    messages.warning(request, "Erről a cégregisztrációról már született döntés.")
    return redirect("company_review_list")


def _notify_company_decision(request, company):
    decision_message = (
        "A cégregisztrációt jóváhagytuk."
        if company.status == CompanyStatus.APPROVED
        else "A cégregisztrációt elutasítottuk."
    )
    if send_company_decision_email(request, company):
        messages.success(request, f"{decision_message} Az értesítő e-mailt elküldtük.")
    else:
        messages.warning(request, f"{decision_message} Az értesítő e-mail küldése nem sikerült.")


@role_required(Role.SUPPORT)
@require_POST
def review_company(request, company_id, decision):
    pending = Company.objects.filter(pk=company_id, status=CompanyStatus.PENDING)
    reason = ""
    if decision == CompanyStatus.REJECTED:
        form = CompanyRejectionForm(request.POST, auto_id=f"company_{company_id}_%s")
        if not form.is_valid():
            if not pending.exists():
                return _company_already_reviewed(request, company_id)
            return _render_company_reviews(request, invalid_company_id=company_id, invalid_form=form)
        reason = form.cleaned_data["reason"]

    with transaction.atomic():
        # The status predicate and both writes are part of one SQL statement.
        updated = pending.update(status=decision, rejection_reason=reason)
        if updated:
            company = Company.objects.select_related("user").get(pk=company_id)
            transaction.on_commit(lambda: _notify_company_decision(request, company))

    if not updated:
        return _company_already_reviewed(request, company_id)
    return redirect("company_review_list")


def _approved_active_company(user):
    company = Company.objects.filter(user=user, status=CompanyStatus.APPROVED, user__is_active=True).first()
    if company is None:
        raise PermissionDenied
    return company


@role_required(Role.COMPANY)
@never_cache
@require_http_methods(["GET", "HEAD", "POST"])
def company_invitation_list(request):
    company = _approved_active_company(request.user)
    form = CompanyInvitationForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        try:
            issue_company_invitation(request, company, form.cleaned_data["email"])
        except ActiveInvitationExists:
            form.add_error("email", "Erre az e-mail-címre már van aktív meghívód.")
        except InvitationDeliveryFailed:
            form.add_error(None, "A meghívó küldése nem sikerült. Próbáld újra később.")
        else:
            messages.success(request, "A meghívót elküldtük.")
            return redirect("company_invitation_list")

    return render(
        request, "accounts/company_invitation_list.html",
        {"form": form, "invitations": company.invitations.all()},
    )


@role_required(Role.COMPANY)
@require_POST
def company_invitation_revoke(request, invitation_id):
    company = _approved_active_company(request.user)
    invitation = get_object_or_404(company.invitations, pk=invitation_id)
    now = timezone.now()
    if company.invitations.active(at=now).filter(pk=invitation.pk).update(revoked_at=now):
        messages.success(request, "A meghívót visszavontuk.")
    else:
        messages.warning(request, "Csak aktív meghívót lehet visszavonni.")
    return redirect("company_invitation_list")


@never_cache
@require_safe
def company_invitation_detail(request, token):
    invitation = company_invitation_from_token(token)
    response = render(
        request, "accounts/company_invitation_detail.html", {"invitation": invitation},
        status=200 if invitation else 404,
    )
    response["Referrer-Policy"] = "no-referrer"
    return response


def resend_verification(request):
    """Ask for a new verification e-mail. The answer never tells whether such an account exists."""
    form = EmailAddressForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        user = User.objects.filter(
            email__iexact=form.cleaned_data["email"], is_active=True, email_verified=False,
        ).first()
        if user is not None:
            send_verification_email(request, user)  # rate limited per address
        return redirect("resend_verification_sent")
    return render(request, "accounts/verification_resend.html", {"form": form})


def resend_verification_sent(request):
    return render(request, "accounts/verification_resend_sent.html")


def verify_email(request, token):
    """Confirm the address from the e-mailed link. It never logs in, so the link is not a login key."""
    user = user_from_verification_token(token)
    if user is None or not user.is_active:
        return render(request, "accounts/verification_invalid.html", status=400)
    mark_email_verified([user.pk])  # a reused link changes nothing
    if user.role == Role.COMPANY:
        messages.success(request, f"Az e-mail-címedet megerősítettük. {COMPANY_APPROVAL_MESSAGE}")
    else:
        messages.success(request, VERIFIED_MESSAGE)
    # The redirect also drops the token from the address bar.
    return redirect("login")


def password_reset(request):
    """Ask for a password reset e-mail. The answer is the same whether or not an e-mail goes out (K3)."""
    form = EmailAddressForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        send_password_reset_email(request, form.cleaned_data["email"])  # silent for unknown addresses; rate limited
        return redirect("password_reset_sent")
    return render(request, "accounts/password_reset.html", {"form": form})


def password_reset_sent(request):
    return render(request, "accounts/password_reset_sent.html")


class PasswordResetConfirm(PasswordResetConfirmView):
    """Django's view: the e-mailed link puts the token in the session and redirects to a fixed address
    (".../uj-jelszo/"), so the token does not stay in the address bar, the Referer header or later log lines.
    """

    reset_url_token = "uj-jelszo"
    template_name = "accounts/password_reset_confirm.html"
    form_class = NewPasswordForm
    success_url = reverse_lazy("login")

    def get_user(self, uidb64):
        # The same accounts as in accounts.emails.password_reset_recipient: Django would also accept one that
        # was deactivated, or made a superuser, after the e-mail went out.
        user = super().get_user(uidb64)
        return user if user is not None and user.is_active and not user.is_superuser else None

    def form_valid(self, form):
        # Saves the password and drops the token from the session. Every existing session of the account ends:
        # Django keeps a hash of the password in each session, and it no longer matches (so no
        # update_session_auth_hash here). There is no login(): the user logs in with the new password.
        response = super().form_valid(form)
        user = form.user
        if self.request.user.is_authenticated:
            logout(self.request)  # whoever is logged in on this browser
        # The e-mailed link proves the mailbox is theirs; this also shows an unverified master in the search.
        mark_email_verified([user.pk])
        # Lift this address's login lockout (axes keys attempts by the lowercased address).
        reset_axes_attempts(username=user.email)
        if user.role == Role.COMPANY:
            messages.success(self.request, f"Jelszavad megváltozott. {COMPANY_APPROVAL_MESSAGE}")
        else:
            messages.success(self.request, PASSWORD_CHANGED_MESSAGE)
        return response
