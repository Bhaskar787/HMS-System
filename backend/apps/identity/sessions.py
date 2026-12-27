"""Shared SimpleJWT session and password credential lifecycle."""
import hashlib
import secrets
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import F
from django.utils.crypto import salted_hmac
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.tokens import RefreshToken

from django.conf import settings

CREDENTIAL_LIFETIME = timedelta(hours=24)


def revoke_user_sessions(user_id):
    get_user_model().objects.filter(pk=user_id).update(
        session_version=F("session_version") + 1,
        credential_digest=None, credential_expires_at=None, credential_purpose="", credential_attempts=0,
    )


def account_eligible(user, audience):
    if not user or not user.is_active:
        return False
    from apps.identity.models import StaffProfile
    from apps.portal.models import PatientAccount
    staff = StaffProfile.objects.filter(user=user).select_related("facility").first()
    patient = PatientAccount.objects.filter(user=user).select_related("patient").first()
    if audience == "staff":
        return bool(not patient and (user.is_superuser or (
            staff and staff.status == StaffProfile.Status.ACTIVE and staff.facility.is_active
        )))
    if audience == "patient":
        from apps.portal.patient_otp import verified_account_for_phone
        return bool(not staff and not user.is_superuser and patient and patient.phone
                    and (verified := verified_account_for_phone(patient.phone)) and verified.user_id == user.pk)
    return False


def issue_tokens(user, audience):
    if not account_eligible(user, audience):
        raise AuthenticationFailed("Invalid account or credentials.")
    refresh = RefreshToken.for_user(user)
    refresh["kind"] = audience
    refresh["session_version"] = user.session_version
    return refresh


def validate_session(user, token, audience, request=None):
    if audience == "patient":
        from apps.portal.models import SyntheticPortalProvenance
        if SyntheticPortalProvenance.objects.filter(account__user=user).exists():
            from apps.portal.local_sms import local_request_allowed
            if request is None or not local_request_allowed(request):
                raise AuthenticationFailed("Session is no longer valid.", code="session_revoked")
    if (token.get("kind") != audience or token.get("session_version") != user.session_version
            or not account_eligible(user, audience)):
        raise AuthenticationFailed("Session is no longer valid.", code="session_revoked")


def credential_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()

def invitation_hash(user_id, code):
    """Bind short invitation codes to the account and protect them with the server key."""
    return salted_hmac("hms.staff.invitation.v1", f"{user_id}:{code}", algorithm="sha256").hexdigest()


def issue_password_credential(user, purpose):
    """Call inside the same transaction as the authorized account operation."""
    if purpose not in ("setup", "reset", "invite"):
        raise ValueError("Unsupported credential purpose")
    token = f"{secrets.randbelow(100_000_000):08d}" if purpose == "invite" else f"{purpose}.{secrets.token_urlsafe(32)}"
    user.credential_digest = invitation_hash(user.pk, token) if purpose == "invite" else credential_hash(token)
    seconds = {"invite": settings.STAFF_INVITE_TTL_SECONDS, "reset": settings.STAFF_RESET_TTL_SECONDS,
               "setup": settings.STAFF_SETUP_TTL_SECONDS}[purpose]
    user.credential_expires_at = timezone.now() + timedelta(seconds=seconds)
    user.credential_attempts = 0
    user.credential_purpose = purpose
    user.save(update_fields=["credential_digest", "credential_expires_at", "credential_purpose", "credential_attempts"])
    return token
