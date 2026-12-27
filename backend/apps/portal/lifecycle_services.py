"""Approved patient portal account and consent lifecycle operations."""
from django.contrib.auth.hashers import check_password
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import record_security_event
from apps.core.lifecycle import (
    LifecycleConflict, LifecyclePolicy, consume_lifecycle_confirmation, issue_lifecycle_confirmation,
)
from apps.identity.access import department_for_request, department_scope_is_valid, facility_for_request, user_has_permission
from apps.identity.selectors import active_role_assignments, staff_profile_for
from apps.identity.sessions import revoke_user_sessions
from apps.identity.models import StaffProfile
from apps.core.modules import is_module_enabled
from apps.patients.models import Consent, Patient
from apps.patients.selectors import visible_patient_queryset
from .models import PatientAccount

REASONS = ("security_concern", "patient_request", "administrative_correction", "consent_withdrawal")


def consent_allows_portal(patient_id):
    records = Consent.objects.filter(patient_id=patient_id, kind=Consent.Kind.PORTAL_LINK)
    # A withdrawn record must never be mistaken for an absent record.
    return not records.exists() or records.filter(withdrawn_at__isnull=True).exists()


def _staff_scope(request, patient, *, portal=False):
    for header, query in (("X-Facility-Code", "facility"), ("X-Department-Code", "department")):
        header_value, query_value = request.headers.get(header), request.GET.get(query)
        if header_value and query_value and header_value != query_value:
            raise PermissionDenied("Conflicting scope context.")
    facility = facility_for_request(request)
    staff = staff_profile_for(request.user)
    if (not facility or not department_scope_is_valid(request) or not staff
        or staff.status != StaffProfile.Status.ACTIVE or staff.facility_id != facility.pk
        or patient.registered_facility_id != facility.pk
        or not visible_patient_queryset(facility).filter(pk=patient.pk).exists()
        or not is_module_enabled(facility, "registration")):
        raise PermissionDenied("Record is unavailable.")
    if portal:
        if (not user_has_permission(request.user, "portal.manage_account_status", facility=facility)
            or not is_module_enabled(facility, "portal")):
            raise PermissionDenied("Facility-wide portal authorization is required.")
        return facility, None
    department = department_for_request(request)
    if not user_has_permission(request.user, "registration.manage_consent", facility=facility, department=department):
        raise PermissionDenied("Consent authorization is required.")
    code = "registration.write"
    if not user_has_permission(request.user, code, facility=facility, department=department):
        raise PermissionDenied("Registration authorization is required.")
    # Patients have no department ownership. Require an explicit access grant
    # for department-only access once the grant workflow is approved.
    wide = all(user_has_permission(request.user, p, facility=facility)
               for p in ("registration.manage_consent", "registration.write"))
    if not wide:
        from apps.patients.selectors import patients_in_department
        if not patients_in_department(visible_patient_queryset(facility), facility=facility,
                                      department=department).filter(pk=patient.pk).exists():
            raise PermissionDenied("Record is unavailable.")
    return facility, department


def _account_policy(action):
    if action not in ("suspend", "restore"):
        raise ValidationError("Unsupported action.")

    def scope(request, row):
        return _staff_scope(request, row.patient, portal=True)

    def inspect(row, facility, department):
        if row.is_active != (action == "suspend"):
            raise LifecycleConflict("Account is already in the requested state.")
        if row.user.is_superuser or hasattr(row.user, "staff_profile"):
            raise LifecycleConflict("Account requires separate identity review.")
        blockers = []
        if action == "restore":
            from .patient_otp import ownership_valid
            if (row.patient.status != Patient.Status.ACTIVE or row.patient.is_restricted
                or not row.user.is_active or not ownership_valid(row)
                or not consent_allows_portal(row.patient_id)):
                blockers.append("Patient eligibility, ownership or portal consent requires review.")
        return {"state": {"active": row.is_active, "user_active": row.user.is_active,
                          "verified": row.is_verified, "phone_verified_at": str(row.phone_verified_at),
                          "patient": str(row.patient_id), "user": row.user_id,
                          "patient_status": row.patient.status, "restricted": row.patient.is_restricted,
                          "session_version": row.user.session_version,
                          "consent": consent_allows_portal(row.patient_id)},
                "dependencies": ["Patient and appointment history will be preserved."], "blockers": blockers}

    return LifecyclePolicy(model=PatientAccount, permission="", scope_resolver=scope,
                           authorize=lambda *args: None, inspect_locked=inspect,
                           audit_action="portal.account.suspended" if action == "suspend" else "portal.account.restored")


def _consent_policy():
    def scope(request, row):
        patient = Patient.objects.select_for_update().get(pk=row.patient_id)
        return _staff_scope(request, patient)

    def inspect(row, facility, department):
        if row.withdrawn_at:
            raise LifecycleConflict("Consent has already been withdrawn.")
        return {"state": {"patient": str(row.patient_id), "kind": row.kind,
                          "version": row.text_version, "granted_at": str(row.granted_at)},
                "dependencies": ["Original consent and patient history will be preserved."],
                "blockers": []}

    return LifecyclePolicy(model=Consent, permission="", scope_resolver=scope,
                           authorize=lambda *args: None, inspect_locked=inspect,
                           audit_action="patient.consent.withdrawn")


def _lock_account_for_patient(patient_id):
    return PatientAccount.objects.select_for_update().filter(patient_id=patient_id).first()


@transaction.atomic
def preview(request, kind, pk, action):
    policy = _consent_policy() if kind == "consent" and action == "withdraw" else (
        _account_policy(action) if kind == "account" else None)
    if policy is None:
        raise ValidationError("Unsupported action.")
    return issue_lifecycle_confirmation(request, policy=policy, resource_id=pk)


@transaction.atomic
def apply(request, kind, pk, action, *, confirmation, reason, confirmed, password):
    if reason not in REASONS or confirmed is not True:
        raise ValidationError("An approved reason and confirmation are required.")
    policy = _consent_policy() if kind == "consent" and action == "withdraw" else (
        _account_policy(action) if kind == "account" else None)
    if policy is None:
        raise ValidationError("Unsupported action.")
    row, facility, _ = consume_lifecycle_confirmation(request, policy=policy, resource_id=pk, token=confirmation)
    if not isinstance(password, str) or not check_password(password, request.user.password):
        raise PermissionDenied("Recent authentication is required.")
    if policy.inspect_locked(row, facility, None)["blockers"]:
        raise LifecycleConflict("Resolve the blockers before continuing.")
    previous = "active"
    if kind == "account":
        previous = "active" if row.is_active else "suspended"
        get_user_model().objects.select_for_update().get(pk=row.user_id)
        row.is_active = action == "restore"
        # The model revokes sessions on both transitions.
        row.save(update_fields=["is_active"])
        state = "active" if row.is_active else "suspended"
    else:
        account = _lock_account_for_patient(row.patient_id)
        row.withdraw()
        state = "withdrawn"
        if row.kind == Consent.Kind.PORTAL_LINK and account:
            revoke_user_sessions(account.user_id)
    record_security_event(request=request, actor=request.user, facility=facility,
        action=policy.audit_action, result="success", resource_type=policy.model._meta.label_lower,
        resource_id=row.pk, metadata={"previous": previous, "new": state, "reason_code": reason,
                  **({"kind": row.kind} if kind == "consent" else {})})
    return {"id": str(row.pk), "state": state}


@transaction.atomic
def record_consent(request, patient_id, *, kind, attested):
    from django.conf import settings
    patient = Patient.objects.select_for_update().filter(pk=patient_id).first()
    if not patient:
        raise PermissionDenied("Record is unavailable.")
    facility, _ = _staff_scope(request, patient)
    if attested is not True or kind not in Consent.Kind.values:
        raise ValidationError("Documented patient consent is required.")
    account = _lock_account_for_patient(patient.pk)
    if kind == Consent.Kind.PORTAL_LINK and not account:
        raise LifecycleConflict("A linked portal account is required.")
    if Consent.objects.filter(patient=patient, kind=kind, withdrawn_at__isnull=True).exists():
        raise LifecycleConflict("An active consent already exists.")
    version = settings.PORTAL_PRIVACY_NOTICE_VERSION if kind == Consent.Kind.PORTAL_LINK else "1.0"
    consent = Consent.objects.create(patient=patient, kind=kind, text_version=version,
                                     granted_at=timezone.now(), captured_by=request.user)
    record_security_event(request=request, actor=request.user, facility=facility,
        action="patient.consent.recorded", result="success", resource_type=Consent._meta.label_lower,
        resource_id=consent.pk, metadata={"kind": kind, "new": "active"})
    return consent
