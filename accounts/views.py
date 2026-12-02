from urllib.parse import urlsplit

from axes.utils import reset as reset_axes_attempts
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.views import LoginView, PasswordResetConfirmView
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve, reverse, reverse_lazy
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe
from django.utils.translation import gettext_lazy as _

from accounts.emails import (
    send_company_decision_email, send_existing_account_notice, send_password_reset_email, send_verification_email,
)
from accounts.forms import (
    CompanyInvitationForm, CompanyRegistrationForm, CompanyRejectionForm, EmailAddressForm, NewPasswordForm,
    RegistrationForm,
)
from accounts.invitation_acceptance import (
    PROFILE_REQUIRED, InvitationAcceptanceError, accept_company_invitation, invitation_error,
    invitation_flow_url, invitation_login_url, recipient_error, recipient_matches,
)
from accounts.invitations import ActiveInvitationExists, InvitationDeliveryFailed, issue_company_invitation
from accounts.models import Company, CompanyStatus, Role, User, mark_email_verified
from accounts.permissions import role_required
from accounts.tokens import company_invitation_from_token, user_from_verification_token

VERIFIED_MESSAGE = _("Az e-mail-címedet megerősítettük, most már beléphetsz.")
PASSWORD_CHANGED_MESSAGE = _("Jelszavad megváltozott, most már beléphetsz az új jelszóval.")
COMPANY_APPROVAL_MESSAGE = _("A belépéshez a cég jóváhagyása is szükséges.")


def register(request, company=False):
    token, invitation = (None, None) if company else _request_invitation(request)
    if not company and "invitation" in request.GET:
        if error := invitation_error(invitation):
            return _render_invitation(request, token, invitation, error, status=404)
    if request.user.is_authenticated:
        if token:
            return _invitation_response(redirect("company_invitation_detail", token=token), token)
        return redirect("home")
    form_class = CompanyRegistrationForm if company else RegistrationForm
    options = {"invited_email": invitation.email.strip().lower()} if invitation else {}
    form = form_class(request.POST or None, **options)
    if request.method == "POST" and form.is_valid():
        user, created = form.save()
        # K3: both branches end in the same redirect, with no message or cookie, so the response does not
        # reveal whether the address already had an account. No login: the e-mailed link comes first.
        if created:
            send_verification_email(request, user, invitation_token=token)
        else:
            send_existing_account_notice(request, user, invitation_token=token)
        return _invitation_response(redirect(invitation_flow_url(
            "company_verification_sent" if company else "verification_sent", token,
        )), token)
    template = "accounts/register_company.html" if company else "accounts/register.html"
    return _invitation_response(render(request, template, {
        "form": form, "invitation": invitation, "login_url": invitation_login_url(token) if token else None,
    }), token)


def verification_sent(request, company=False):
    token = _request_invitation(request)[0] if not company else None
    return _render_verification_step(request, "accounts/verification_sent.html", token, company_registration=company)


def _request_invitation(request):
    token = request.GET.get("invitation")
    invitation = company_invitation_from_token(token, include_inactive=True) if token else None
    return (token, invitation) if invitation is not None else (None, None)


def _invitation_response(response, token):
    if token:
        # The browser needs a same-origin Origin header for Django's CSRF check on form POSTs.
        response["Referrer-Policy"] = "same-origin"
        response["Cache-Control"] = "private, no-store"
    return response


def _render_verification_step(request, template, token, *, status=200, **context):
    return _invitation_response(render(request, template, {
        **context,
        "login_url": invitation_login_url(token) if token else reverse("login"),
        "resend_url": invitation_flow_url("resend_verification", token),
    }, status=status), token)


class AccountLoginView(LoginView):
    def invitation_token(self):
        try:
            match = resolve(urlsplit(self.get_redirect_url()).path)
        except (Resolver404, ValueError):
            return None
        if match.url_name == "company_invitation_detail":
            return match.kwargs["token"]
        return None

    def get_form_kwargs(self):
        token = self.invitation_token()
        return {**super().get_form_kwargs(), "resend_url": invitation_flow_url("resend_verification", token)}

    def get_context_data(self, **kwargs):
        return {**super().get_context_data(**kwargs), "register_url": invitation_flow_url("register", self.invitation_token())}

    def dispatch(self, request, *args, **kwargs):
        return _invitation_response(super().dispatch(request, *args, **kwargs), self.invitation_token())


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
    messages.warning(request, _("Erről a cégregisztrációról már született döntés."))
    return redirect("company_review_list")


def _notify_company_decision(request, company):
    decision_message = (
        _("A cégregisztrációt jóváhagytuk.")
        if company.status == CompanyStatus.APPROVED
        else _("A cégregisztrációt elutasítottuk.")
    )
    if send_company_decision_email(request, company):
        messages.success(request, "%s %s" % (decision_message, _("Az értesítő e-mailt elküldtük.")))
    else:
        messages.warning(request, "%s %s" % (decision_message, _("Az értesítő e-mail küldése nem sikerült.")))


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
            form.add_error("email", _("Erre az e-mail-címre már van aktív meghívód."))
        except InvitationDeliveryFailed:
            form.add_error(None, _("A meghívó küldése nem sikerült. Próbáld újra később."))
        else:
            messages.success(request, _("A meghívót elküldtük."))
            return redirect("company_invitation_list")

    return render(
        request, "accounts/company_invitation_list.html",
        {
            "form": form, "invitations": company.invitations.all(),
            "masters": company.masters.select_related("user").prefetch_related("professions").order_by("user__name", "pk"),
        },
    )


@role_required(Role.COMPANY)
@require_POST
def company_invitation_revoke(request, invitation_id):
    company = _approved_active_company(request.user)
    invitation = get_object_or_404(company.invitations, pk=invitation_id)
    now = timezone.now()
    if company.invitations.active(at=now).filter(pk=invitation.pk).update(revoked_at=now):
        messages.success(request, _("A meghívót visszavontuk."))
    else:
        messages.warning(request, _("Csak aktív meghívót lehet visszavonni."))
    return redirect("company_invitation_list")


@never_cache
@require_safe
def company_invitation_detail(request, token):
    invitation = company_invitation_from_token(token, include_inactive=True)
    if error := invitation_error(invitation):
        return _render_invitation(request, token, invitation, error, status=404)
    error = recipient_error(invitation, request.user) if request.user.is_authenticated else None
    return _render_invitation(request, token, invitation, error)


def _render_invitation(request, token, invitation, error, *, status=200):
    context = {"invitation": invitation, "error": error}
    if error == PROFILE_REQUIRED:
        context["profile_url"] = reverse("listings:master_profile")
    if not error:
        context.update(
            accept_url=reverse("company_invitation_accept", args=[token]),
            login_url=invitation_login_url(token),
            register_url=invitation_flow_url("register", token),
        )
    return _invitation_response(render(request, "accounts/company_invitation_detail.html", context, status=status), token)


@require_POST
def company_invitation_accept(request, token):
    if not request.user.is_authenticated:
        return _invitation_response(redirect(invitation_login_url(token)), token)
    try:
        company = accept_company_invitation(token, request.user.pk)
    except InvitationAcceptanceError as error:
        invitation = company_invitation_from_token(token, include_inactive=True)
        return _render_invitation(request, token, invitation, str(error), status=404 if invitation_error(invitation) else 403)
    messages.success(request, _("Elfogadtad a meghívót. Mostantól a(z) %(company)s mesterei közé tartozol.") % {"company": company.name})
    return _invitation_response(redirect("listings:master_profile"), token)


def resend_verification(request):
    """Ask for a new verification e-mail. The answer never tells whether such an account exists."""
    token, invitation = _request_invitation(request)
    form = EmailAddressForm(request.POST or None, initial={"email": invitation.email} if invitation else None)
    if request.method == "POST" and form.is_valid():
        user = User.objects.filter(
            email__iexact=form.cleaned_data["email"], is_active=True, email_verified=False,
        ).first()
        if user is not None:
            continuation = token if invitation and recipient_matches(invitation, user.email) else None
            send_verification_email(request, user, invitation_token=continuation)  # rate limited per address
        return _invitation_response(redirect(invitation_flow_url("resend_verification_sent", token)), token)
    return _render_verification_step(request, "accounts/verification_resend.html", token, form=form)


def resend_verification_sent(request):
    token, _ = _request_invitation(request)
    return _render_verification_step(request, "accounts/verification_resend_sent.html", token)


def verify_email(request, token):
    """Confirm the address from the e-mailed link. It never logs in, so the link is not a login key."""
    invitation_token, invitation = _request_invitation(request)
    user = user_from_verification_token(token)
    if user is None or not user.is_active:
        return _render_verification_step(request, "accounts/verification_invalid.html", invitation_token, status=400)
    mark_email_verified([user.pk])  # a reused link changes nothing
    if user.role == Role.COMPANY:
        messages.success(request, "%s %s" % (_("Az e-mail-címedet megerősítettük."), COMPANY_APPROVAL_MESSAGE))
    else:
        messages.success(request, VERIFIED_MESSAGE)
    # The redirect also drops the token from the address bar.
    login_url = invitation_login_url(invitation_token) if invitation and recipient_matches(invitation, user.email) else reverse("login")
    return _invitation_response(redirect(login_url), invitation_token)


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
            messages.success(self.request, "%s %s" % (_("Jelszavad megváltozott."), COMPANY_APPROVAL_MESSAGE))
        else:
            messages.success(self.request, PASSWORD_CHANGED_MESSAGE)
        return response
