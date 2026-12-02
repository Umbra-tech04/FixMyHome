"""Signed, expiring e-mail verification tokens (django.core.signing, no database table).

The payload holds the user's id and a keyed hash (HMAC-SHA256 with SECRET_KEY) of the e-mail address, so a
token stops working when the address changes. Signing does not encrypt, and the token ends up in URLs and
access logs; the keyed hash keeps the address out of them, and without SECRET_KEY nobody can check a guessed
address against a logged token.
The salt keeps these tokens apart from every other signed value made with the same SECRET_KEY.
Using a token twice is harmless: verifying an already verified account changes nothing.
"""

import hashlib
import hmac
from datetime import timedelta

from django.core import signing
from django.utils.crypto import salted_hmac

from accounts.models import CompanyInvitation, User

VERIFICATION_SALT = "accounts.email-verification"
VERIFICATION_MAX_AGE = timedelta(hours=24)
EMAIL_HASH_SALT = "accounts.email-verification.email-hash"


def email_hash(email: str) -> str:
    """HMAC-SHA256 (hex) of the trimmed, lowercased address, keyed with SECRET_KEY and its own salt."""
    return salted_hmac(EMAIL_HASH_SALT, email.strip().lower(), algorithm="sha256").hexdigest()


def make_verification_token(user: User) -> str:
    return signing.dumps({"uid": user.pk, "email_hash": email_hash(user.email)}, salt=VERIFICATION_SALT)


def user_from_verification_token(token: str) -> User | None:
    """The token's user, or None if the token is forged, expired, malformed or no longer matches the account."""
    try:
        payload = signing.loads(token, salt=VERIFICATION_SALT, max_age=VERIFICATION_MAX_AGE)
    except signing.BadSignature:  # SignatureExpired is a subclass
        return None
    if not isinstance(payload, dict):
        return None
    uid, expected_hash = payload.get("uid"), payload.get("email_hash")
    if not isinstance(uid, int) or not isinstance(expected_hash, str):
        return None
    user = User.objects.filter(pk=uid).first()
    if user is None or not hmac.compare_digest(email_hash(user.email), expected_hash):
        return None
    return user


def company_invitation_token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def company_invitation_from_token(token: str, *, include_inactive=False) -> CompanyInvitation | None:
    """Resolve a bearer token, optionally including invitations with a terminal status."""
    invitations = CompanyInvitation.objects.all() if include_inactive else CompanyInvitation.objects.active()
    return invitations.select_related("company__user").filter(token_digest=company_invitation_token_digest(token)).first()
