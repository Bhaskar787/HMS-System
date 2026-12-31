"""Transactional submission, exact version pinning and early cancellation."""
import hmac
import json
import re

from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.crypto import salted_hmac
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from apps.charges.services import capture_charge, release_source
from apps.core.audit import record_security_event
from apps.core.models import Department
from apps.core.services import next_number
from apps.platform_ops.outbox import emit_event
from apps.portal.local_sms import allowed_phone
from apps.portal.models import PatientAccount, SyntheticPortalProvenance
from apps.portal.otp import keyed
from apps.portal.patient_otp import exclusive_self_contact
from apps.scheduling.services import _share_lock

from .models import LabCommandReceipt, LabOrder, LabOrderedTest, LabPanelMember, LabTest
from .order_access import DISPOSITION, PLACE, REQUEST_CANCEL, authorize_order
from .selectors import effective_versions, performing_departments

ACCESSION_SERIES = "LIS_ACCESSION"
ACCESSION_SCOPE = re.compile(r"[A-Z0-9][A-Z0-9_-]{0,9}")
COMMAND_KEY = re.compile(r"[A-Za-z0-9._~-]{1,128}")
MAX_ORDER_ITEMS = 250


class OrderConflict(APIException):
    status_code = 409
    default_detail = "Laboratory order state changed. Reload and try again."


def _audit(request, order, action):
    record_security_event(
        request=request, actor=request.user, facility=order.facility, action=f"laboratory.order.{action}",
        result="success", resource_type="laboratory.laborder", resource_id=order.pk,
        metadata={"revision": order.revision, "status": order.status},
    )


def _command(request, scope, operation, payload):
    key = request.headers.get("Idempotency-Key", "")
    if not COMMAND_KEY.fullmatch(key):
        raise ValidationError({"idempotency_key": "A valid Idempotency-Key header is required."})
    canonical = json.dumps({"department": scope.department.pk, "payload": payload}, sort_keys=True,
                           default=str, separators=(",", ":"))
    fingerprint = salted_hmac("laboratory.order.idempotency", canonical, algorithm="sha256").hexdigest()
    receipt = LabCommandReceipt.objects.filter(facility=scope.facility, actor=request.user,
                                                command=operation, key=key).first()
    if receipt and not hmac.compare_digest(receipt.fingerprint, fingerprint):
        raise OrderConflict("This idempotency key was already used for a different order command.")
    return receipt, {
        "facility": scope.facility, "actor": request.user, "command": operation,
        "key": key, "fingerprint": fingerprint,
    }


def _patient(scope, patient_id):
    patient = scope.patients().select_for_update().filter(pk=patient_id).first()
    if not patient or not scope.patients().filter(pk=patient_id).exists():
        raise PermissionDenied("The patient is unavailable in this order scope.")
    return patient


def _provenance(patient):
    account = PatientAccount.objects.select_for_update(of=("self",), no_key=True, nowait=True).filter(
        patient=patient, is_active=True, is_verified=False, phone_verified_at__isnull=True,
        contact_reverification_required=False, user__is_active=True, user__is_superuser=False,
        user__staff_profile__isnull=True,
    ).first()
    proof = SyntheticPortalProvenance.objects.filter(account=account).first() if account else None
    if (
        not proof or not account.phone or not allowed_phone(account.phone)
        or not hmac.compare_digest(proof.phone_digest, keyed("synthetic-provenance", account.phone))
        or not exclusive_self_contact(patient, account.phone)
    ):
        raise PermissionDenied("Server-verified synthetic patient provenance is required.")
    return proof


def _existing(scope, order_id, *, lock=False):
    order = get_object_or_404(scope.orders(), pk=order_id)
    patient = _patient(scope, order.patient_id)
    _provenance(patient)
    rows = scope.orders()
    if lock:
        rows = rows.select_for_update(of=("self",))
    return get_object_or_404(rows, pk=order_id)


def _requested_definitions(facility, tests, day):
    ids = {row["test_version_id"] for row in tests}
    current = effective_versions(facility, day)
    member_rows = LabPanelMember.objects.select_related("member_version__test").order_by("position")
    roots = {
        row.pk: row for row in current.filter(pk__in=ids).select_related("test").prefetch_related(
            Prefetch("members", queryset=member_rows))
    }
    if len(roots) != len(ids):
        raise OrderConflict("One or more requested catalogue versions are no longer orderable.")
    if len(tests) > 1 and any(row.test.specialty for row in roots.values()):
        # A report covers its whole order, so another test would have to wait days for the culture.
        raise ValidationError("Order each culture or histopathology test on its own.")
    routes = {row.department_id for row in roots.values()}
    if len(routes) != 1:
        raise ValidationError("Submit a separate order for each performing laboratory department.")
    department_id = routes.pop()

    plans = []
    pinned_members = set()
    count = len(tests)
    for row in tests:
        version = roots[row["test_version_id"]]
        chosen = set(row["optional_member_version_ids"])
        members = list(version.members.all()) if version.test.kind == LabTest.Kind.PANEL else []
        allowed = {member.member_version_id for member in members if not member.required}
        if not chosen <= allowed:
            raise ValidationError("Select optional versions from the requested panel definition.")
        selected = [member for member in members if member.required or member.member_version_id in chosen]
        if version.test.kind == LabTest.Kind.PANEL and not any(member.required for member in selected):
            raise OrderConflict("A requested panel no longer has an eligible required member.")
        plans.append((version, selected))
        pinned_members.update(member.member_version_id for member in selected)
        count += len(selected)
    if count > MAX_ORDER_ITEMS:
        raise ValidationError("The expanded order exceeds 250 items.")
    if pinned_members and current.filter(pk__in=pinned_members, department_id=department_id,
                                        test__kind=LabTest.Kind.SINGLE).count() != len(pinned_members):
        raise OrderConflict("One or more pinned panel members are no longer orderable.")
    return department_id, plans


def _create_items(order, plans):
    rows = []
    position = 1
    for version, members in plans:
        parent = None
        if version.test.kind == LabTest.Kind.PANEL:
            parent = LabOrderedTest.objects.create(
                order=order, test_version=version, kind=LabOrderedTest.Kind.PANEL, position=position,
                created_by=order.placed_by, updated_by=order.placed_by,
            )
        else:
            rows.append(LabOrderedTest(order=order, test_version=version, kind=LabOrderedTest.Kind.TEST,
                                       position=position, created_by=order.placed_by, updated_by=order.placed_by))
        position += 1
        for member in members:
            rows.append(LabOrderedTest(order=order, test_version=member.member_version, kind=LabOrderedTest.Kind.TEST,
                                       position=position, parent=parent, panel_member=member,
                                       created_by=order.placed_by, updated_by=order.placed_by))
            position += 1
    LabOrderedTest.objects.bulk_create(rows)


def _capture_charges(order, plans):
    """One charge per test or panel asked for. A panel is one charge, whatever its members."""
    for version, _members in plans:
        capture_charge(
            facility=order.facility, patient=order.patient, source_module="laboratory", source_type="lab_order", source_id=order.pk,
            charge_key=version.test.code, service_code=f"LAB-{version.test.code}", description=version.name,
            occurred_at=order.requested_at)


@transaction.atomic
def submit(request, payload):
    scope = authorize_order(request, PLACE, lock=True)
    if payload.get("encounter_id"):
        from apps.emr.authorization import lock_mutation_scope
        lock_mutation_scope(request)
    receipt, receipt_fields = _command(request, scope, LabCommandReceipt.Command.SUBMIT, payload)
    if receipt:
        return _existing(scope, receipt.order_id), False
    patient = _patient(scope, payload["patient_id"])
    proof = _provenance(patient)
    encounter = None
    if payload.get("encounter_id"):
        from apps.core.modules import is_module_enabled
        from apps.emr.authorization import clinical_encounters
        from apps.emr.models import Encounter
        from apps.identity.lifecycle_services import lock_active_scope
        if not is_module_enabled(scope.facility, "emr"):
            raise PermissionDenied("The clinical module is disabled.")
        lock_active_scope(scope.facility, scope.department)
        encounter = clinical_encounters(request, "emr.write")[1].select_for_update(of=("self",)).filter(
            pk=payload["encounter_id"], patient=patient, facility=scope.facility,
            department=scope.department, practitioner=scope.practitioner, status__in=Encounter.ACTIVE,
        ).first()
        if not encounter:
            raise PermissionDenied("An active authorized treating encounter is required.")
    now = timezone.now()
    department_id, plans = _requested_definitions(scope.facility, payload["tests"], timezone.localdate(now))
    _share_lock(Department, department_id)
    if not performing_departments(scope.facility).filter(pk=department_id).exists():
        raise OrderConflict("The performing laboratory department is no longer eligible.")
    if not scope.patients().filter(pk=patient.pk).exists():
        raise PermissionDenied("The patient access grant is no longer available.")
    facility_code = scope.facility.code
    if not ACCESSION_SCOPE.fullmatch(facility_code):
        raise OrderConflict("The facility code is ineligible for laboratory accession numbering.")
    sequence = next_number(scope=facility_code, series_type=ACCESSION_SERIES)
    order = LabOrder.objects.create(
        facility=scope.facility, requesting_department=scope.department, performing_department_id=department_id,
        patient=patient, encounter=encounter, synthetic_provenance=proof, ordering_practitioner=scope.practitioner, placed_by=request.user,
        requested_at=now, priority=payload["priority"], clinical_context=payload["clinical_context"],
        accession=f"LIS-{facility_code}-{sequence:08d}", accession_sequence=sequence,
        created_by=request.user, updated_by=request.user,
    )
    _create_items(order, plans)
    _capture_charges(order, plans)
    LabCommandReceipt.objects.create(order=order, **receipt_fields)
    _audit(request, order, "submitted")
    emit_event(facility=order.facility, event_type="order.placed", aggregate_type="lab_order", aggregate_id=order.pk, payload={"accession": order.accession, "priority": order.priority, "status": order.status})
    return order, True


@transaction.atomic
def cancellation(request, order_id, operation, payload):
    requesting = operation == LabCommandReceipt.Command.REQUEST_CANCELLATION
    scope = authorize_order(request, REQUEST_CANCEL if requesting else DISPOSITION, lock=True)
    receipt, receipt_fields = _command(request, scope, operation, {"order": order_id, **payload})
    order = _existing(scope, receipt.order_id if receipt else order_id, lock=not receipt)
    if receipt:
        return order
    expected_state = LabOrder.Status.SUBMITTED if requesting else LabOrder.Status.CANCELLATION_REQUESTED
    if (order.revision != payload["expected_revision"] or order.status != expected_state
            or order.specimens.exists()):
        raise OrderConflict("The order revision or cancellation state is no longer current.")
    now = timezone.now()
    if requesting:
        order.status = LabOrder.Status.CANCELLATION_REQUESTED
        order.cancellation_reason = payload["reason"]
        order.cancellation_requested_at = now
        order.cancellation_requested_by = request.user
        fields = ["status", "cancellation_reason", "cancellation_requested_at", "cancellation_requested_by"]
    else:
        if order.cancellation_requested_by_id == request.user.pk:
            raise PermissionDenied("An independent laboratory actor must approve cancellation.")
        order.status = LabOrder.Status.CANCELLED
        order.cancelled_at = now
        order.cancelled_by = request.user
        fields = ["status", "cancelled_at", "cancelled_by"]
        release_source(facility=order.facility, source_module="laboratory", source_type="lab_order", source_id=order.pk,
                       reason=f"Laboratory order cancelled: {order.get_cancellation_reason_display().lower()}",
                       actor=request.user, request=request)
    order.revision += 1
    order.updated_by = request.user
    order.save(update_fields=[*fields, "revision", "updated_by"])
    LabCommandReceipt.objects.create(order=order, **receipt_fields)
    _audit(request, order, "cancellation_requested" if requesting else "cancelled")
    return order
