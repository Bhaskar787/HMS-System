"""Patient ownership checks and transactional OTP completion."""
import hashlib
import secrets
import uuid
from datetime import date, timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from apps.core.audit import record_security_event
from apps.core.models import Facility
from apps.identity.access import facility_for_request, department_scope_is_valid, user_has_permission
from apps.identity.models import RolePermission
from apps.identity.selectors import active_role_assignments
from apps.identity.sessions import issue_tokens, revoke_user_sessions
from apps.patients.models import Consent, Patient, PatientContact
from apps.patients.services import DuplicatePatientError, register_patient
from .models import AssistedVerification, PatientAccount, SyntheticPortalProvenance
from .otp import OTPError, mobile_number
from .local_sms import allowed_phone, local_otp_configuration_valid, local_provider_enabled

RECOVERY_REASONS = ("legacy_account", "email_only", "unverified_contact", "identity_review")


def ticket_digest(ticket):
    return hashlib.sha256(ticket.encode()).hexdigest()


def exclusive_self_contact(patient, phone, *, verified=False):
    contacts = PatientContact.objects.filter(kind="mobile", value_normalized=phone, is_current=True)
    if contacts.exclude(patient=patient).exists():
        return False
    return contacts.filter(patient=patient, belongs_to="self",
                           **({"is_verified": True} if verified else {})).exists()


def phone_conflicts(phone, patient=None, account=None):
    contacts = PatientContact.objects.filter(kind="mobile", value_normalized=phone, is_current=True)
    accounts = PatientAccount.objects.filter(phone=phone)
    if patient:
        contacts = contacts.exclude(patient=patient)
    if account:
        accounts = accounts.exclude(pk=account.pk)
    return contacts.exists() or accounts.exists()


def eligible_patient(patient):
    return bool(patient and patient.status == Patient.Status.ACTIVE and not patient.is_restricted
                and patient.registered_facility.is_active
                and patient.registered_facility.code == settings.PORTAL_FACILITY_CODE)


def verified_account_for_phone(phone):
    account = PatientAccount.objects.select_related("user", "patient__registered_facility").filter(
        phone=phone, is_active=True,
        user__is_active=True, user__is_superuser=False, user__staff_profile__isnull=True,
    ).first()
    if not account or not eligible_patient(account.patient):
        return None
    if not ownership_valid(account) or not portal_consent_valid(account.patient_id):
        return None
    return account


def portal_consent_valid(patient_id):
    from .lifecycle_services import consent_allows_portal
    return consent_allows_portal(patient_id)


def ownership_valid(account):
    """Check ownership independently of the administrative active flag."""
    phone = account.phone
    if account.contact_reverification_required or not phone:
        return False
    provenance = SyntheticPortalProvenance.objects.filter(account=account).first()
    if provenance:
        from .otp import keyed
        import hmac
        return bool(local_provider_enabled() and local_otp_configuration_valid() and allowed_phone(phone)
                and hmac.compare_digest(provenance.phone_digest, keyed("synthetic-provenance", phone))
                and exclusive_self_contact(account.patient, phone))
    return bool(not local_provider_enabled() and account.is_verified and account.phone_verified_at
                and exclusive_self_contact(account.patient, phone, verified=True))


def link_candidate(uhid, phone, ticket=""):
    patient = Patient.objects.select_related("registered_facility").filter(uhid__iexact=uhid).first()
    if not eligible_patient(patient):
        return None
    account = PatientAccount.objects.filter(patient=patient).first()
    if account and (not account.is_active or not account.user.is_active or account.user.is_superuser
                    or hasattr(account, "synthetic_provenance") or hasattr(account.user, "staff_profile") or account.phone_verified_at):
        return None
    if phone_conflicts(phone, patient, account):
        return None
    if ticket:
        grant = AssistedVerification.objects.filter(ticket_digest=ticket_digest(ticket), patient=patient,
            facility=patient.registered_facility, consumed_at__isnull=True, expires_at__gt=timezone.now()).first()
        if not grant:
            return None
        from .otp import keyed
        if grant.contact_key != keyed("contact", phone):
            return None
        return {"patient_id": str(patient.pk), "grant_id": str(grant.pk),
                "account_id": account.pk if account else None}
    # Legacy contact flags have no verification timestamp or proof of current
    # ownership. Require an in-person grant for existing records as well.
    return None


def _tokens(account):
    refresh = issue_tokens(account.user, "patient")
    return account, {"access": str(refresh.access_token), "refresh": str(refresh)}


def _new_account(patient, phone, email=None):
    user = get_user_model().objects.create_user(username=f"patient-{uuid.uuid4().hex}", password=None)
    synthetic = local_provider_enabled()
    account = PatientAccount.objects.create(user=user, patient=patient, phone=phone, email=email,
        is_verified=not synthetic, phone_verified_at=None if synthetic else timezone.now(),
        consent_at=timezone.now())
    if synthetic:
        from .otp import keyed
        SyntheticPortalProvenance.objects.create(account=account, phone_digest=keyed("synthetic-provenance", phone))
    return account


def complete_registration(payload):
    phone = payload["phone"]
    from .access import portal_facility
    facility = portal_facility("registration", lock=True)
    # The registration service locks the facility group before duplicate detection.
    list(Facility.objects.select_for_update().filter(group_code=facility.group_code).order_by("pk").values_list("pk", flat=True))
    if phone_conflicts(phone) or (payload.get("email") and PatientAccount.objects.filter(email=payload["email"]).exists()):
        raise OTPError("Please contact the hospital to complete registration.", 409)
    if local_provider_enabled() and not (local_otp_configuration_valid() and allowed_phone(phone)):
        raise OTPError()
    contacts = [{"kind": "mobile", "value": phone, "is_primary": True,
                 "is_verified": not local_provider_enabled()}]
    if payload.get("email"):
        contacts.append({"kind": "email", "value": payload["email"], "is_primary": True})
    try:
        patient = register_patient(facility=facility, registered_by=None, data={
            "name": payload["name"], "sex": payload["sex"], "dob": date.fromisoformat(payload["dob"]),
            "contacts": contacts, "consents": [{"kind": "treatment_and_data",
                "text_version": payload["consent_version"]}],
        })
        account = _new_account(patient, phone, payload.get("email") or None)
        consent = Consent.objects.create(patient=patient, kind=Consent.Kind.PORTAL_LINK,
            text_version=payload["consent_version"], granted_at=timezone.now())
        record_security_event(request=None, actor=account.user, facility=facility,
            action="patient.consent.recorded", result="success", resource_type=Consent._meta.label_lower,
            resource_id=consent.pk, metadata={"kind": consent.kind, "new": "active"})
    except (DuplicatePatientError, IntegrityError, ValidationError):
        raise OTPError("Please contact the hospital to complete registration.", 409) from None
    return _tokens(account)


def complete_link(payload, request):
    if local_provider_enabled():
        raise OTPError("Please contact the hospital for assistance.")
    from .access import portal_facility
    facility = portal_facility("registration", lock=True)
    patient = Patient.objects.select_for_update().select_related("registered_facility").filter(pk=payload["patient_id"]).first()
    if not eligible_patient(patient) or patient.registered_facility_id != facility.pk:
        raise OTPError("Please contact the hospital for assistance.")
    account = PatientAccount.objects.select_for_update().filter(patient=patient).first()
    if (account.pk if account else None) != payload.get("account_id") or (account and (
            not account.is_active or not account.user.is_active or account.user.is_superuser
            or hasattr(account.user, "staff_profile") or account.phone_verified_at)):
        raise OTPError("Please contact the hospital for assistance.")
    phone = payload["phone"]
    if phone_conflicts(phone, patient, account):
        raise OTPError("Please contact the hospital for assistance.")
    grant = None
    if payload.get("grant_id"):
        from .otp import keyed
        grant = AssistedVerification.objects.select_for_update().filter(pk=payload["grant_id"],
            patient=patient, facility=patient.registered_facility, consumed_at__isnull=True,
            expires_at__gt=timezone.now(), contact_key=keyed("contact", phone)).first()
        if not grant:
            raise OTPError("Please contact the hospital for assistance.")
    else:
        raise OTPError("Please contact the hospital for assistance.")
    try:
        if account:
            if hasattr(account, "synthetic_provenance"):
                raise OTPError("Please contact the hospital for assistance.")
            account.contact_reverification_required = False
            account.phone = phone
            account.is_verified = True
            account.phone_verified_at = timezone.now()
            account.save(update_fields=["phone", "is_verified", "phone_verified_at", "contact_reverification_required"])
            revoke_user_sessions(account.user_id)
            account.user.refresh_from_db()
        else:
            account = _new_account(patient, phone)
        contact = PatientContact.objects.filter(patient=patient, kind="mobile", belongs_to="self", is_current=True,
                                                value_normalized=phone).first()
        if contact:
            contact.is_verified = True
            contact.save(update_fields=["is_verified"])
        else:
            # Keep historical contacts. A new verified number need not replace the primary contact.
            PatientContact.objects.create(patient=patient, kind="mobile", value=phone,
                                          belongs_to="self", is_verified=True, is_primary=False)
        Consent.objects.get_or_create(patient=patient, kind="portal_link", withdrawn_at__isnull=True,
            defaults={"text_version": payload["consent_version"], "granted_at": timezone.now()})
        if grant:
            grant.consumed_at = timezone.now()
            grant.save(update_fields=["consumed_at"])
    except IntegrityError:
        raise OTPError("Please contact the hospital for assistance.", 409) from None
    return _tokens(account)


def complete_login(payload):
    from .access import portal_facility
    portal_facility(lock=True)
    account_id = payload.get("account_id")
    # Serialize OTP completion with account suspension and bind challenges to the
    # session generation, so a pre-suspension code cannot work after restoration.
    account = PatientAccount.objects.select_for_update().filter(pk=account_id).first() if account_id else None
    if account:
        get_user_model().objects.select_for_update().get(pk=account.user_id)
    verified = verified_account_for_phone(payload["phone"]) if account else None
    if (not verified or verified.pk != account_id
            or payload.get("session_version") != verified.user.session_version):
        raise OTPError()
    return _tokens(verified)


@transaction.atomic
def authorize_recovery(request, patient_id, phone, reason, in_person):
    if local_provider_enabled():
        raise OTPError("Local synthetic verification cannot authorize account recovery.", 403)
    from .access import portal_facility, validate_portal_selection
    validate_portal_selection(request)
    portal = portal_facility("registration", lock=True)
    facility = facility_for_request(request)
    if not facility or facility.pk != portal.pk:
        raise PermissionDenied("Facility-wide recovery authorization is required.")
    assigned_groups = active_role_assignments(request.user).filter(
        facility=facility, department__isnull=True).values("group_id")
    explicit_grant = RolePermission.objects.filter(group_id__in=assigned_groups,
        permission__code="portal.recover_account").exists()
    # Patient records have no department ownership. Only facility-wide grants qualify.
    if (not facility or not explicit_grant or not department_scope_is_valid(request) or request.headers.get("X-Department-Code")
            or request.GET.get("department") or not all(user_has_permission(request.user, code,
                facility=facility, department=None) for code in ("registration.write", "portal.recover_account"))):
        raise PermissionDenied("Facility-wide recovery authorization is required.")
    if not in_person or reason not in RECOVERY_REASONS:
        raise OTPError("Confirm in-person verification and select a recovery reason.")
    phone = mobile_number(phone)
    patient = Patient.objects.select_for_update().filter(pk=patient_id, registered_facility=facility,
                                                        is_restricted=False).first()
    if not eligible_patient(patient):
        raise OTPError("Patient is not eligible for recovery.", 404)
    account = PatientAccount.objects.filter(patient=patient).first()
    if (account and (not account.is_active or not account.user.is_active or account.user.is_superuser
                     or hasattr(account.user, "staff_profile") or account.phone_verified_at)) or phone_conflicts(phone, patient, account):
        raise OTPError("This account or mobile requires further identity review.", 409)
    now = timezone.now()
    AssistedVerification.objects.filter(patient=patient, consumed_at__isnull=True).update(consumed_at=now)
    ticket = secrets.token_urlsafe(32)
    from .otp import keyed
    if len(settings.PORTAL_OTP_HMAC_KEY) < 32:
        raise OTPError("Mobile verification is not configured.", 503)
    grant = AssistedVerification.objects.create(patient=patient, facility=facility, staff=request.user,
        ticket_digest=ticket_digest(ticket), contact_key=keyed("contact", phone), reason=reason,
        verified_in_person_at=now, expires_at=now + timedelta(hours=24))
    record_security_event(request=request, actor=request.user, facility=facility,
        action="portal.recovery.authorized", result="success", resource_type="assisted_verification",
        resource_id=grant.pk, metadata={"reason": reason, "verified_at": now.isoformat(), "outcome": "authorized"})
    return ticket
