from datetime import timedelta
from secrets import token_urlsafe

from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from accounts.emails import send_company_invitation_email
from accounts.models import Company
from accounts.tokens import company_invitation_token_digest

INVITATION_LIFETIME = timedelta(days=7)


class ActiveInvitationExists(Exception):
    pass


class InvitationDeliveryFailed(Exception):
    pass


@transaction.atomic
def issue_company_invitation(request, company: Company, email: str) -> None:
    """Issue an invitation for an authorized company and a normalized address."""
    now = timezone.now()
    pending = company.invitations.pending().filter(email=email)
    # Make the first database operation a write so SQLite can serialize concurrent issuers.
    pending.filter(expires_at__lte=now).update(expired_at=F("expires_at"))
    if pending.exists():
        raise ActiveInvitationExists

    token = token_urlsafe(32)
    try:
        with transaction.atomic():
            invitation = company.invitations.create(
                email=email,
                token_digest=company_invitation_token_digest(token),
                created_at=now,
                expires_at=now + INVITATION_LIFETIME,
            )
    except IntegrityError:
        # On PostgreSQL another issuer can insert after our existence check.
        if pending.exists():
            raise ActiveInvitationExists from None
        raise

    if not send_company_invitation_email(request, invitation, token):
        raise InvitationDeliveryFailed
