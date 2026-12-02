"""Account e-mails: plain text, rendered from templates/accounts/email/. The ones someone else triggers (a company
decision, an invitation) are in the recipient's language (User.language); the rest in the language of the request,
which is the recipient's own."""

import logging
import smtplib
from contextlib import nullcontext

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import send_mail
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils import translation
from django.utils.http import urlsafe_base64_encode

from accounts.models import Company, CompanyInvitation, CompanyStatus, User
from accounts.ratelimit import allow_already_registered_email, allow_password_reset_email, allow_verification_email
from accounts.tokens import make_verification_token

logger = logging.getLogger(__name__)


def _render(request, template: str, **context) -> tuple[str, str]:
    """The (subject, body) of one e-mail."""
    context.setdefault("login_url", request.build_absolute_uri(reverse("login")))
    context["site_name"] = settings.SITE_NAME
    subject = " ".join(render_to_string(f"accounts/email/{template}_subject.txt", context).split())
    body = render_to_string(f"accounts/email/{template}_body.txt", context)
    return subject, body


def _send(request, template: str, user: User, **context) -> bool:
    return _deliver(template, user.email, *_render(request, template, user=user, **context))


def _deliver(template: str, email: str, subject: str, body: str) -> bool:
    """Send one e-mail and report whether the backend accepted it."""
    try:
        if send_mail(subject, body, None, [email]) == 1:
            return True
    except (smtplib.SMTPException, OSError, UnicodeError) as error:
        # UnicodeError: the console backend on a non-UTF-8 stdout (Windows; fix with PYTHONUTF8=1).
        # Only the exception type is logged: e.g. SMTPRecipientsRefused would print the address.
        logger.error("Could not send the %s e-mail: %s", template, type(error).__name__)
    else:
        logger.error("The mail backend did not send the %s e-mail", template)
    return False


def send_company_decision_email(request, company: Company) -> bool:
    template = "company_approved" if company.status == CompanyStatus.APPROVED else "company_rejected"
    with translation.override(company.user.language):  # the company's language, not the support's
        return _send(request, template, company.user, company=company)


def send_company_invitation_email(request, invitation: CompanyInvitation, token: str) -> bool:
    template = "company_invitation"
    invitation_url = request.build_absolute_uri(reverse("company_invitation_detail", args=[token]))
    # The invited master's language if they have an account; a new address gets the inviting company's.
    invitee = User.objects.filter(email__iexact=invitation.email).first()
    with translation.override(invitee.language) if invitee else nullcontext():
        subject, body = _render(request, template, company=invitation.company, invitation_url=invitation_url)
    return _deliver(template, invitation.email, subject, body)


def send_verification_email(request, user: User, *, invitation_token=None) -> None:
    """Send a fresh verification link, unless this address hit the resend limit (accounts.ratelimit)."""
    if not allow_verification_email(user.email):
        return
    # build_absolute_uri uses the Host header, which ALLOWED_HOSTS has already checked.
    query = {"invitation": invitation_token} if invitation_token else None
    verify_url = request.build_absolute_uri(reverse("verify_email", args=[make_verification_token(user)], query=query))
    _send(request, "verification", user, verify_url=verify_url)


def send_existing_account_notice(request, user: User, *, invitation_token=None) -> None:
    """Someone registered with an address that already has an account (K3): tell the owner, nobody else.

    A still unverified owner gets a new verification e-mail instead, since "log in" would not work for them.
    """
    if not user.is_active:
        return
    if not user.email_verified:
        send_verification_email(request, user, invitation_token=invitation_token)
    elif allow_already_registered_email(user.email):
        password_reset_url = request.build_absolute_uri(reverse("password_reset"))
        next_path = reverse("company_invitation_detail", args=[invitation_token]) if invitation_token else None
        login_url = request.build_absolute_uri(reverse("login", query={"next": next_path} if next_path else None))
        _send(request, "already_registered", user, password_reset_url=password_reset_url, login_url=login_url)


def password_reset_recipient(email: str) -> User | None:
    """The account that may get a reset e-mail for this address, or None.

    Inactive accounts get none, and neither do superusers: they change their password with
    "manage.py changepassword", so a taken-over mailbox cannot hand out full admin rights.
    Unusable passwords are skipped, as Django's own PasswordResetForm does.
    """
    user = User.objects.filter(email__iexact=email.strip(), is_active=True, is_superuser=False).first()
    if user is None or not user.has_usable_password():
        return None
    return user


def send_password_reset_email(request, email: str) -> None:
    """Send a reset link to the account of this address, if there is one that may get it (K3: silent otherwise).

    Timing: the e-mail is built for every address, so only the delivery itself differs between the branches.
    """
    user = password_reset_recipient(email)
    # Only real recipients touch the rate limit cache, so random addresses cannot push real counters out of it.
    deliver = user is not None and allow_password_reset_email(user.email)
    target = user if user is not None else User(email=email, password="!")  # unsaved stand-in, never sent
    uid = urlsafe_base64_encode(force_bytes(target.pk))
    token = default_token_generator.make_token(target)
    reset_url = request.build_absolute_uri(reverse("password_reset_confirm", args=[uid, token]))
    subject, body = _render(request, "password_reset", user=target, reset_url=reset_url)
    if deliver:
        _deliver("password_reset", user.email, subject, body)
