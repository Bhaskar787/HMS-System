"""Transactional synthetic receiving, disposition and recollection requests."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone

from .models import LabCommandReceipt, LabOrder, LabSpecimen, LabSpecimenEvent
from .order_access import SPECIMEN_DISPOSITION, authorize_order
from .order_services import OrderConflict, _command, _existing
from .specimen_selectors import RECOLLECTION, TERMINAL_SPECIMENS, visible_specimens
from .specimen_services import _audit_event, _replay

COMMAND = LabCommandReceipt.Command
STATUS = LabSpecimen.Status
EVENT = LabSpecimenEvent.Kind
TRANSITIONS = {
    COMMAND.RECEIVE: (STATUS.COLLECTED, STATUS.RECEIVED, EVENT.RECEIVED),
    COMMAND.ACCEPT: (STATUS.RECEIVED, STATUS.ACCEPTED, EVENT.ACCEPTED),
    COMMAND.REJECT: (STATUS.RECEIVED, STATUS.REJECTED, EVENT.REJECTED),
    COMMAND.INVALIDATE: (STATUS.ACCEPTED, STATUS.INVALIDATED, EVENT.INVALIDATED),
}


@transaction.atomic
def disposition(request, specimen_id, operation, payload):
    scope = authorize_order(request, SPECIMEN_DISPOSITION, lock=True)
    receipt, receipt_fields = _command(request, scope, operation, {"specimen": specimen_id, **payload})
    if receipt:
        return _replay(scope, receipt)

    specimen = get_object_or_404(visible_specimens(scope), pk=specimen_id)
    order = _existing(scope, specimen.order_id, lock=True)
    specimen = get_object_or_404(visible_specimens(scope).select_for_update(of=("self",)), pk=specimen_id)
    if order.status != LabOrder.Status.IN_PROGRESS or specimen.revision != payload["expected_revision"]:
        raise OrderConflict("The order or specimen revision is no longer current.")
    if operation == COMMAND.RECOLLECT:
        if specimen.status not in TERMINAL_SPECIMENS or specimen.events.filter(kind=RECOLLECTION).exists():
            raise OrderConflict("A recollection request requires a rejected or invalidated specimen with no prior request.")
        kind = RECOLLECTION
        new = specimen.status
    else:
        expected, new, kind = TRANSITIONS[operation]
        if specimen.status != expected:
            raise OrderConflict("This specimen action is unavailable in its current state.")

    previous = specimen.status
    specimen.status = new
    specimen.revision += 1
    specimen.updated_by = request.user
    specimen.save(update_fields=["status", "revision", "updated_by"])
    event = _audit_event(request, specimen, kind, previous=previous, reason=payload.get("reason", ""),
                         location=scope.department)
    if kind in (EVENT.REJECTED, EVENT.INVALIDATED):
        specimen.assignments.filter(deactivated_by__isnull=True).update(
            deactivated_by=event, updated_by=request.user, updated_at=timezone.now(),
        )
    if kind == EVENT.INVALIDATED:
        from .result_services import invalidate_sample_results
        invalidate_sample_results(request, specimen, event)
    order.revision += 1
    order.updated_by = request.user
    order.save(update_fields=["revision", "updated_by"])
    LabCommandReceipt.objects.create(order=order, specimen_event=event, **receipt_fields)
    return get_object_or_404(visible_specimens(scope), pk=specimen.pk), event
