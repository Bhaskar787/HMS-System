"""Explicit, independently approved department access to facility patient identities."""
from datetime import timedelta
from hashlib import sha256
import json

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import record_security_event
from apps.core.lifecycle import (LifecycleConflict, LifecyclePolicy, consume_lifecycle_confirmation,
                                 issue_lifecycle_confirmation)
from apps.core.models import Department, Facility
from apps.identity.access import (department_for_request, department_scope_is_valid,
                                   facility_for_request, user_has_permission, granted_permission_codes)
from apps.identity.models import StaffProfile
from apps.identity.lifecycle_services import lock_active_scope
from .models import (Patient, PatientDepartmentAccessGrant as Grant,
                     PatientDepartmentAccessRequest as AccessRequest)
from .selectors import authorized_patients, visible_patient_queryset

GRANT = "registration.grant_patient_access"
REVOKE = "registration.revoke_patient_access"
DECISION_REASONS = ("appropriate_access", "insufficient_basis", "incorrect_department", "security_concern")
REVOKE_REASONS = ("care_complete", "incorrect_access", "security_concern", "department_change")
REQUEST_LIFETIME = timedelta(hours=24)
MAX_DURATION = timedelta(days=30)


def unavailable():
    raise PermissionDenied("Access is unavailable.")


def context(request):
    facility = facility_for_request(request)
    staff = StaffProfile.objects.filter(user=request.user, status=StaffProfile.Status.ACTIVE).first()
    if (not facility or not department_scope_is_valid(request) or not staff
            or staff.facility_id != facility.pk or not request.user.is_active):
        unavailable()
    return facility, staff


def has_wide(request, facility, code):
    if code in (GRANT, REVOKE) and code not in granted_permission_codes(
            request.user, facility=facility, explicit_only=True):
        return False
    return user_has_permission(request.user, code, facility=facility)


def wide(request, facility, *codes):
    if not all(has_wide(request, facility, code) for code in codes):
        unavailable()


def lock_context(request, facility, department_id, patient_id):
    # Shared scope locks precede actor and patient locks. Scope deactivation
    # takes an exclusive lock on the corresponding scope row.
    department = Department.objects.filter(pk=department_id, facility=facility, is_active=True).first()
    if department is None:
        unavailable()
    lock_active_scope(facility, department)
    actor = get_user_model().objects.select_for_update(no_key=True).filter(pk=request.user.pk, is_active=True).first()
    if not actor:
        unavailable()
    request.user = actor
    patient = visible_patient_queryset(facility).select_for_update().filter(pk=patient_id).first()
    if not patient or patient.status != Patient.Status.ACTIVE:
        unavailable()
    return department, patient


def request_authority(request, facility, department, patient):
    codes = ("registration.read", "registration.write")
    if all(user_has_permission(request.user, c, facility=facility) for c in codes):
        return
    actual = department_for_request(request)
    if (not actual or actual.pk != department.pk or not authorized_patients(
            request, facility, codes).filter(pk=patient.pk).exists()):
        unavailable()


def independent(request, facility, department, row):
    wide(request, facility, "registration.read", GRANT)
    staff = StaffProfile.objects.filter(user=request.user, facility=facility, status=StaffProfile.Status.ACTIVE).first()
    if not staff or staff.department_id == department.pk or row.requester_id == request.user.pk:
        raise PermissionDenied("Independent approval from another department is required.")


def _fresh_password(request, password):
    if not isinstance(password, str) or not check_password(password, request.user.password):
        raise PermissionDenied("Password reauthentication is required.")


def _audit(request, facility, action, row, reason, actor=None):
    record_security_event(request=request, actor=request.user if request else actor, facility=facility,
        action="patient.department_access." + action, result="success",
        resource_type=row._meta.label_lower, resource_id=row.pk, metadata={"reason_code": reason})


def _snapshot(patient, department, extra):
    return {"dependencies": ["Patient eligibility and department verified.", "Access remains subject to operation permissions."],
            "blockers": [], "patient_version": patient.updated_at.isoformat(),
            "patient_status": patient.status, "restricted": patient.is_restricted,
            "department": department.pk, "extra": extra}


def _policy(model, facility, patient, department, action, extra):
    return LifecyclePolicy(model=model, permission="", scope_resolver=lambda r, obj: (facility, None),
        authorize=lambda *args: None,
        inspect_locked=lambda *args: _snapshot(patient, department, extra),
        audit_action="patient.access." + action)


def _preview(request, policy, resource_id):
    result = issue_lifecycle_confirmation(request, policy=policy, resource_id=resource_id)
    return {k: v for k, v in result.items() if k != "dependencies"} | {
        "dependencies": result["dependencies"]}


def _consume(request, policy, resource_id, token, password, confirmed):
    if confirmed is not True:
        raise ValidationError("Confirmation is required.")
    _fresh_password(request, password)
    consume_lifecycle_confirmation(request, policy=policy, resource_id=resource_id, token=token)


def _create_context(request, patient_id, department_id, purpose, expires_at):
    facility, _ = context(request)
    department, patient = lock_context(request, facility, department_id, patient_id)
    request_authority(request, facility, department, patient)
    now = timezone.now()
    if purpose not in AccessRequest.Purpose.values or not now < expires_at <= now + MAX_DURATION:
        raise ValidationError("Choose a valid purpose and an expiry within 30 days.")
    extra = [str(department.pk), purpose, expires_at.isoformat()]
    policy = _policy(Patient, facility, patient, department, "request", extra)
    return facility, department, patient, policy


@transaction.atomic
def preview_request(request, patient_id, department_id, purpose, expires_at):
    _, _, patient, policy = _create_context(request, patient_id, department_id, purpose, expires_at)
    return _preview(request, policy, patient.pk)


@transaction.atomic
def create_request(request, patient_id, department_id, purpose, expires_at, token, password, confirmed):
    facility, department, patient, policy = _create_context(request, patient_id, department_id, purpose, expires_at)
    _consume(request, policy, patient.pk, token, password, confirmed)
    now = timezone.now()
    current = Grant.objects.filter(patient=patient, department=department, closed_at__isnull=True,
                                   expires_at__gt=now).first()
    if current and expires_at <= current.expires_at:
        raise LifecycleConflict("A renewal must extend the current grant expiry.")
    for expired in AccessRequest.objects.select_for_update().filter(patient=patient, department=department,
            status=AccessRequest.Status.PENDING, expires_at__lte=now):
        expired.status, expired.decided_by, expired.decided_at = AccessRequest.Status.EXPIRED, request.user, now
        expired.decision_reason = "request_expired"
        expired.save(update_fields=["status", "decided_by", "decided_at", "decision_reason"])
        _audit(request, facility, "expired", expired, "request_expired")
    if AccessRequest.objects.filter(patient=patient, department=department,
            status=AccessRequest.Status.PENDING, expires_at__gt=now).exists():
        raise LifecycleConflict("A pending request already exists.")
    row = AccessRequest.objects.create(patient=patient, facility=facility, department=department,
        requester=request.user, purpose=purpose, requested_expires_at=expires_at,
        expires_at=min(now + REQUEST_LIFETIME, expires_at))
    _audit(request, facility, "requested", row, purpose)
    return row


def _row_context(request, model, row_id):
    facility, _ = context(request)
    ref = model.objects.filter(pk=row_id, facility=facility).values("patient_id", "department_id").first()
    if not ref:
        unavailable()
    department, patient = lock_context(request, facility, ref["department_id"], ref["patient_id"])
    row = model.objects.select_for_update().get(pk=row_id, facility=facility)
    return facility, department, patient, row


def _decision_context(request, row_id, action, reason):
    facility, department, patient, row = _row_context(request, AccessRequest, row_id)
    independent(request, facility, department, row)
    if (action not in ("approve", "reject") or reason not in DECISION_REASONS
            or (action == "approve") != (reason == "appropriate_access")):
        raise ValidationError("Select an approved decision reason.")
    now = timezone.now()
    if row.status != AccessRequest.Status.PENDING or row.expires_at <= now or row.requested_expires_at <= now:
        raise LifecycleConflict("The request expired or was already decided.")
    if action == "approve" and not all(user_has_permission(
            get_user_model().objects.get(pk=row.requester_id), c, facility=facility)
            for c in ("registration.read", "registration.write")):
        # Department requesters must still have their original department access.
        requester = get_user_model().objects.get(pk=row.requester_id)
        if not all(user_has_permission(requester, c, facility=facility, department=department)
                   for c in ("registration.read", "registration.write")) or not Grant.objects.filter(
                       patient=patient, department=department, facility=facility,
                       closed_at__isnull=True, expires_at__gt=now).exists():
            unavailable()
    grants = list(Grant.objects.filter(patient=patient, department=department, closed_at__isnull=True)
                  .order_by("pk").values_list("pk", "expires_at"))
    if action == "approve" and any(exp > now and exp >= row.requested_expires_at for _, exp in grants):
        raise LifecycleConflict("A renewal must extend the current grant expiry.")
    extra = [str(row.pk), row.status, row.purpose, row.requested_expires_at.isoformat(),
             row.expires_at.isoformat(), str(row.requester_id), reason,
             [(str(pk), exp.isoformat()) for pk, exp in grants]]
    return facility, department, patient, row, _policy(AccessRequest, facility, patient, department, action, extra)


@transaction.atomic
def preview_decision(request, row_id, action, reason):
    *_, row, policy = _decision_context(request, row_id, action, reason)
    return _preview(request, policy, row.pk)


@transaction.atomic
def decide(request, row_id, action, reason, token, password, confirmed):
    facility, department, patient, row, policy = _decision_context(request, row_id, action, reason)
    _consume(request, policy, row.pk, token, password, confirmed)
    now = timezone.now()
    if action == "approve":
        for old in Grant.objects.select_for_update().filter(patient=patient, department=department, closed_at__isnull=True):
            old.closed_at = now
            if old.expires_at > now:
                if old.expires_at >= row.requested_expires_at:
                    raise LifecycleConflict("A renewal must extend the current grant expiry.")
                old.closure, old.closed_by, old.closure_reason = Grant.Closure.SUPERSEDED, request.user, "renewal_approved"
                old.save(update_fields=["closed_at", "closure", "closed_by", "closure_reason"])
                _audit(request, facility, "superseded", old, "renewal_approved")
            else:
                old.closure = Grant.Closure.EXPIRED
                old.save(update_fields=["closed_at", "closure"])
                _audit(request, facility, "expired", old, "natural_expiry")
        expiry = min(row.requested_expires_at, now + MAX_DURATION)
        if expiry <= now:
            raise LifecycleConflict("The request expired.")
        grant = Grant.objects.create(patient=patient, facility=facility, department=department, request=row,
            issued_by=request.user, issued_at=now, expires_at=expiry, purpose=row.purpose)
        _audit(request, facility, "issued", grant, reason)
    row.status = AccessRequest.Status.APPROVED if action == "approve" else AccessRequest.Status.REJECTED
    row.decided_by, row.decided_at, row.decision_reason = request.user, now, reason
    row.save(update_fields=["status", "decided_by", "decided_at", "decision_reason"])
    _audit(request, facility, action, row, reason)
    return row


def _revoke_context(request, row_id, reason):
    facility, department, patient, row = _row_context(request, Grant, row_id)
    wide(request, facility, "registration.read", REVOKE)
    if reason not in REVOKE_REASONS:
        raise ValidationError("Select an approved revocation reason.")
    if row.closed_at or row.expires_at <= timezone.now():
        raise LifecycleConflict("The grant is no longer active.")
    return facility, row, _policy(Grant, facility, patient, department, "revoke",
        [str(row.pk), row.expires_at.isoformat(), reason])


@transaction.atomic
def preview_revoke(request, row_id, reason):
    _, row, policy = _revoke_context(request, row_id, reason)
    return _preview(request, policy, row.pk)


@transaction.atomic
def revoke(request, row_id, reason, token, password, confirmed):
    facility, row, policy = _revoke_context(request, row_id, reason)
    _consume(request, policy, row.pk, token, password, confirmed)
    row.closed_at, row.closed_by, row.closure, row.closure_reason = timezone.now(), request.user, Grant.Closure.REVOKED, reason
    row.save(update_fields=["closed_at", "closed_by", "closure", "closure_reason"])
    _audit(request, facility, "revoked", row, reason)
    now = timezone.now()
    for pending in AccessRequest.objects.select_for_update().filter(
            patient=row.patient, department=row.department, facility=facility, status=AccessRequest.Status.PENDING):
        pending.status, pending.decided_by, pending.decided_at = AccessRequest.Status.EXPIRED, request.user, now
        pending.decision_reason = "access_revoked"
        pending.save(update_fields=["status", "decided_by", "decided_at", "decision_reason"])
        _audit(request, facility, "invalidated", pending, "access_revoked")
    return row


def invalidate_access(*, request, facility, reason, patient=None, department=None, actor=None):
    """Called under the enclosing scope/patient lock. Restoration never reopens history."""
    now = timezone.now()
    filters = {"facility": facility}
    if patient:
        filters["patient"] = patient
    if department:
        filters["department"] = department
    for row in Grant.objects.select_for_update().filter(**filters, closed_at__isnull=True).order_by("pk"):
        row.closed_at = now
        if row.expires_at <= now:
            row.closure = Grant.Closure.EXPIRED
        else:
            row.closure, row.closed_by, row.closure_reason = Grant.Closure.INVALIDATED, request.user if request else actor, reason
        row.save(update_fields=["closed_at", "closure", "closed_by", "closure_reason"])
        _audit(request, facility, "invalidated", row, reason, actor)
    for row in AccessRequest.objects.select_for_update().filter(
            **filters, status=AccessRequest.Status.PENDING).order_by("pk"):
        row.status, row.decided_at, row.decided_by = AccessRequest.Status.EXPIRED, now, request.user if request else actor
        row.decision_reason = reason
        row.save(update_fields=["status", "decided_at", "decided_by", "decision_reason"])
        _audit(request, facility, "invalidated", row, reason, actor)
