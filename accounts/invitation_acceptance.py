from django.db import transaction
from django.db.models.functions import Now
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from accounts.models import Company, CompanyInvitation, CompanyInvitationStatus, CompanyStatus, MasterProfile, Role, User
from accounts.tokens import company_invitation_from_token, company_invitation_token_digest


INVITATION_ERRORS = {
    CompanyInvitationStatus.EXPIRED: _("Ez a meghívó lejárt. Kérj új meghívót a cégtől."),
    CompanyInvitationStatus.REVOKED: _("A cég visszavonta ezt a meghívót."),
    CompanyInvitationStatus.ACCEPTED: _("Ezt a meghívót már felhasználták."),
}
PROFILE_REQUIRED = _("Add meg a mesterprofilod alapadatait, majd nyisd meg újra a meghívót.")
COMPANY_INACTIVE = _("A meghívó cég jelenleg nem aktív.")


class InvitationAcceptanceError(Exception):
    pass


def invitation_error(invitation):
    if invitation is None:
        return _("Érvénytelen meghívólink.")
    if error := INVITATION_ERRORS.get(invitation.status):
        return error
    if invitation.company.status != CompanyStatus.APPROVED or not invitation.company.user.is_active:
        return COMPANY_INACTIVE
    return None


def recipient_matches(invitation, email):
    return invitation.email.strip().lower() == email.strip().lower()


def recipient_error(invitation, user):
    if user.role != Role.MASTER:
        return _("Ezt a meghívót csak mesterfiókkal fogadhatod el.")
    if not recipient_matches(invitation, user.email):
        return _("A meghívót másik e-mail-címre küldték. Lépj be a meghívott címmel.")
    if not user.is_active or not user.email_verified:
        return _("A meghívó elfogadásához aktív fiók és megerősített e-mail-cím szükséges.")
    return None


def invitation_login_url(token):
    detail = reverse("company_invitation_detail", args=[token])
    return reverse("login", query={"next": detail})


def invitation_flow_url(view_name, token):
    return reverse(view_name, query={"invitation": token} if token else None)


@transaction.atomic
def accept_company_invitation(token, user_id):
    invitations = CompanyInvitation.objects.filter(token_digest=company_invitation_token_digest(token))
    # The first statement claims the active invitation. SQLite serializes writers and PostgreSQL
    # rechecks the predicate after a concurrent update. Any later rejection rolls back the claim.
    if not invitations.active(at=Now()).update(accepted_at=Now()):
        invitation = company_invitation_from_token(token, include_inactive=True)
        raise InvitationAcceptanceError(invitation_error(invitation) or _("Ez a meghívó jelenleg nem használható."))

    invitation = invitations.get()
    user = User.objects.select_for_update().filter(pk=user_id).first()
    if user is None:
        raise InvitationAcceptanceError(_("A meghívó elfogadásához lépj be mesterfiókkal."))
    if error := recipient_error(invitation, user):
        raise InvitationAcceptanceError(error)

    company = Company.objects.select_for_update().select_related("user").get(pk=invitation.company_id)
    if company.status != CompanyStatus.APPROVED or not company.user.is_active:
        raise InvitationAcceptanceError(COMPANY_INACTIVE)
    if invitation.expires_at <= timezone.now():
        raise InvitationAcceptanceError(INVITATION_ERRORS[CompanyInvitationStatus.EXPIRED])

    profile = MasterProfile.objects.select_for_update().filter(user=user).first()
    if profile is None:
        raise InvitationAcceptanceError(PROFILE_REQUIRED)
    if profile.company_id == company.pk:
        raise InvitationAcceptanceError(_("Már ehhez a céghez tartozol."))
    if profile.company_id is not None:
        raise InvitationAcceptanceError(_("Már egy másik céghez tartozol. Egy mester egyszerre egy céghez tartozhat."))
    profile.company = company
    profile.save(update_fields=["company"])
    return company
