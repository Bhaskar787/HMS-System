"""Collection, assignment and label transactions for the synthetic LIS."""
import secrets

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.audit import record_security_event
from apps.core.models import Department
from apps.patients.normalize import normalize_name
from apps.scheduling.services import _share_lock

from .models import LabCommandReceipt, LabOrder, LabOrderedTest, LabSpecimen, LabSpecimenAssignment, LabSpecimenEvent
from .order_access import COLLECT, authorize_order
from .order_services import OrderConflict, _command, _existing
from .selectors import performing_departments
from .specimen_selectors import COLLECTABLE, RECOLLECTION, TERMINAL_SPECIMENS, visible_specimens


def _barcode():
    return secrets.token_hex(12).upper()


def _audit(request, specimen, action, **metadata):
    record_security_event(
        request=request, actor=request.user, facility=specimen.order.facility, action=f"laboratory.specimen.{action}",
        result="success", resource_type="laboratory.labspecimen", resource_id=specimen.pk, metadata=metadata,
    )


def _audit_event(request, specimen, kind, *, reason="", previous=None, location=None):
    event = LabSpecimenEvent.objects.create(
        specimen=specimen, actor=request.user, kind=kind, reason=reason, sequence=specimen.revision,
        occurred_at=specimen.collected_at if kind == LabSpecimenEvent.Kind.COLLECTED else timezone.now(),
        created_by=request.user, updated_by=request.user, location=location or specimen.collection_department,
        previous_status=(specimen.status if previous is None else previous), new_status=specimen.status,
    )
    _audit(request, specimen, kind, revision=specimen.revision, **({"reason_code": reason} if reason else {}))
    return event


def _validate_slots(order, payload):
    selected = {(row["ordered_test_id"], row["requirement_id"]) for row in payload["assignments"]}
    if len(selected) != len(payload["assignments"]):
        raise ValidationError("Each ordered test requirement must occur once per collection.")
    item_ids = {item_id for item_id, _ in selected}
    items = LabOrderedTest.objects.filter(order=order, pk__in=item_ids, kind=LabOrderedTest.Kind.TEST,
                                          test_version__department=order.performing_department).prefetch_related(
        "test_version__specimen_requirements",
    ).order_by("position")
    slots = []
    for item in items:
        for requirement in item.test_version.specimen_requirements.all():
            if (item.pk, requirement.pk) in selected:
                slots.append((item, requirement))
    if len(slots) != len(selected):
        raise ValidationError("Select exact requirement slots from this order's pinned test versions.")
    if any(requirement.specimen_type != payload["specimen_type"] or requirement.container_type != payload["container_type"]
           for _, requirement in slots):
        raise ValidationError("Specimen and container types must match every selected requirement.")
    groups = {requirement.sharing_group for _, requirement in slots}
    if len(slots) > 1 and (len(groups) != 1 or "" in groups):
        raise ValidationError("Sharing requires an identical explicitly configured group for every selected requirement.")

    latest = {(row.ordered_test_id, row.requirement_id): row for row in
              LabSpecimenAssignment.objects.filter(ordered_test_id__in=item_ids, replacement__isnull=True)}
    pending = {event.specimen_id for event in LabSpecimenEvent.objects.filter(
        specimen_id__in={row.specimen_id for row in latest.values()}, kind=RECOLLECTION)}
    result = []
    for item, requirement in slots:
        previous = latest.get((item.pk, requirement.pk))
        if previous and (not previous.deactivated_by_id or previous.specimen_id not in pending):
            raise OrderConflict("A selected specimen requirement is fulfilled or awaits a recollection request.")
        result.append((item, requirement, previous))
    return result


def _create_specimen(request, scope, order, payload):
    for _ in range(4):
        try:
            # The savepoint preserves the command transaction if a barcode collides.
            with transaction.atomic():
                return LabSpecimen.objects.create(
                    order=order, collection_department=scope.department, collector=scope.practitioner,
                    collected_at=timezone.now(), specimen_type=payload["specimen_type"],
                    container_type=payload["container_type"], barcode=_barcode(),
                    created_by=request.user, updated_by=request.user,
                )
        except IntegrityError as exc:
            if getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None) != "lab_specimen_barcode_unique":
                raise
    raise OrderConflict("A new specimen barcode could not be allocated. Retry the collection.")


def _replay(scope, receipt):
    specimen = get_object_or_404(visible_specimens(scope), pk=receipt.specimen_event.specimen_id)
    _existing(scope, specimen.order_id)
    return specimen, receipt.specimen_event


@transaction.atomic
def collect(request, order_id, payload):
    scope = authorize_order(request, COLLECT, lock=True)
    command = LabCommandReceipt.Command.COLLECT
    receipt, receipt_fields = _command(request, scope, command, {"order": order_id, **payload})
    if receipt:
        specimen, event = _replay(scope, receipt)
        return specimen, event, False

    order = _existing(scope, order_id, lock=True)
    if order.status not in COLLECTABLE or order.revision != payload["expected_revision"]:
        raise OrderConflict("The order revision or collection status is no longer current.")
    patient = order.patient
    if (
        payload["confirmed_uhid"] != patient.uhid
        or normalize_name(payload["confirmed_patient_name"]) != patient.name_normalized
    ):
        raise OrderConflict("The supplied synthetic identity does not match the collection task.")
    _share_lock(Department, order.performing_department_id)
    if not performing_departments(scope.facility).filter(pk=order.performing_department_id).exists():
        raise OrderConflict("The performing laboratory department is unavailable.")
    slots = _validate_slots(order, payload)
    if not scope.patients().filter(pk=order.patient_id).exists():
        raise OrderConflict("The patient authorization for this collection task has changed.")

    specimen = _create_specimen(request, scope, order, payload)
    LabSpecimenAssignment.objects.bulk_create(
        LabSpecimenAssignment(specimen=specimen, ordered_test=item, requirement=requirement, created_by=request.user,
                             updated_by=request.user, replaces=previous)
        for item, requirement, previous in slots
    )
    event = _audit_event(request, specimen, LabSpecimenEvent.Kind.COLLECTED, previous="")
    _audit(request, specimen, "assigned", assignment_count=len(slots))
    _audit(request, specimen, "barcode_issued")
    replacement_count = sum(previous is not None for _, _, previous in slots)
    if replacement_count:
        _audit(request, specimen, "replacement_collected", assignment_count=replacement_count)
    order.status = LabOrder.Status.IN_PROGRESS
    order.revision += 1
    order.updated_by = request.user
    order.save(update_fields=["status", "revision", "updated_by"])
    LabCommandReceipt.objects.create(order=order, specimen_event=event, **receipt_fields)
    return specimen, event, True


@transaction.atomic
def issue_label(request, specimen_id, operation, payload):
    scope = authorize_order(request, COLLECT, lock=True)
    receipt, receipt_fields = _command(request, scope, operation, {"specimen": specimen_id, **payload})
    if receipt:
        specimen, event = _replay(scope, receipt)
        if specimen.status in TERMINAL_SPECIMENS:
            raise OrderConflict("Labels are unavailable for terminal specimens.")
        return specimen, event

    specimen = get_object_or_404(visible_specimens(scope), pk=specimen_id)
    _existing(scope, specimen.order_id, lock=True)
    specimen = get_object_or_404(visible_specimens(scope).select_for_update(of=("self",)), pk=specimen_id)
    if (specimen.order.status != LabOrder.Status.IN_PROGRESS
            or specimen.status != LabSpecimen.Status.COLLECTED or specimen.revision != payload["expected_revision"]):
        raise OrderConflict("The specimen revision or label status is no longer current.")
    reprint = operation == LabCommandReceipt.Command.REPRINT
    already_issued = specimen.events.filter(kind=LabSpecimenEvent.Kind.LABEL_ISSUED).exists()
    if reprint != already_issued:
        raise OrderConflict("Issue the first label once, then use the reprint command.")
    specimen.revision += 1
    specimen.updated_by = request.user
    specimen.save(update_fields=["revision", "updated_by"])
    kind = LabSpecimenEvent.Kind.LABEL_REPRINTED if reprint else LabSpecimenEvent.Kind.LABEL_ISSUED
    event = _audit_event(request, specimen, kind, reason=payload.get("reason", ""))
    LabCommandReceipt.objects.create(order=specimen.order, specimen_event=event, **receipt_fields)
    return specimen, event
