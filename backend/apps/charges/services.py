"""The only way other modules create, cancel or settle a pending charge."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.audit import record_security_event

from .models import PendingCharge


@transaction.atomic
def capture_charge(
    *, facility, patient, source_module: str, source_type: str, source_id, service_code: str, description: str,
    quantity=Decimal("1"), unit_price=None, occurred_at=None, charge_key: str = "main",
) -> PendingCharge:
    """Record a billable event. Call inside the transaction that saves the event.

    Repeating the same event returns the first row. Repeating it with a different
    patient, service, quantity or price is refused: cancel and recapture instead.
    """
    if patient.tenant_id != facility.tenant_id:
        raise ValidationError("Patient and facility belong to different hospital groups.")
    quantity = Decimal(str(quantity))
    unit_price = None if unit_price is None else Decimal(str(unit_price))
    if quantity <= 0 or (unit_price is not None and unit_price < 0):
        raise ValidationError("Charge quantity must be positive and price cannot be negative.")
    row, created = PendingCharge.objects.get_or_create(
        facility=facility, source_module=source_module, source_type=source_type, source_id=str(source_id),
        charge_key=charge_key,
        defaults={
            "tenant_id": facility.tenant_id, "patient": patient, "service_code": service_code,
            "description": description, "quantity": quantity, "unit_price": unit_price,
            "occurred_at": occurred_at or timezone.now(),
        },
    )
    if not created and (row.patient_id, row.service_code, row.quantity, row.unit_price) != (
        patient.pk, service_code, quantity, unit_price
    ):
        raise ValidationError("This event already has a different charge.")
    return row


def _locked_pending(facility, charge_id) -> PendingCharge:
    row = PendingCharge.objects.select_for_update().get(pk=charge_id, facility=facility)
    if row.status != PendingCharge.Status.PENDING:
        raise ValidationError(f"This charge is already {row.status}.")
    return row


@transaction.atomic
def cancel_charge(*, facility, charge_id, reason: str, actor, request=None) -> PendingCharge:
    """Cancel before billing. A billed charge needs a refund or credit note instead."""
    if not reason.strip():
        raise ValidationError("A reason is required to cancel a charge.")
    row = _locked_pending(facility, charge_id)
    row.status = PendingCharge.Status.CANCELLED
    row.cancel_reason = reason.strip()
    row.save(update_fields=["status", "cancel_reason"])
    record_security_event(
        request=request, actor=actor, facility=facility, action="charges.cancelled", result="success",
        resource_type="pending_charge", resource_id=row.pk, metadata={"source_module": row.source_module},
    )
    return row


@transaction.atomic
def mark_billed(*, facility, charge_id, reference: str) -> PendingCharge:
    """Called by billing, in the transaction that saves the invoice line."""
    if not reference:
        raise ValidationError("An invoice reference is required.")
    row = _locked_pending(facility, charge_id)
    row.status = PendingCharge.Status.BILLED
    row.billed_reference = reference
    row.save(update_fields=["status", "billed_reference"])
    return row


@transaction.atomic
def release_source(*, facility, source_module: str, source_type: str, source_id, reason: str, actor=None, request=None) -> None:
    """The event was cancelled where it happened. Charges still waiting are cancelled. A billed
    one is only marked, because an issued bill is corrected by a credit note: billing lists it."""
    rows = PendingCharge.objects.select_for_update().filter(
        facility=facility, source_module=source_module, source_type=source_type, source_id=str(source_id),
    ).exclude(status=PendingCharge.Status.CANCELLED).order_by("pk")
    for row in rows:
        if row.status == PendingCharge.Status.PENDING:
            cancel_charge(facility=facility, charge_id=row.pk, reason=reason[:250], actor=actor, request=request)
        elif row.source_cancelled_at is None:
            row.source_cancelled_at, row.source_cancel_reason = timezone.now(), reason[:250]
            row.save(update_fields=["source_cancelled_at", "source_cancel_reason"])
            record_security_event(
                request=request, actor=actor, facility=facility, action="charges.cancelled_after_billing", result="success",
                resource_type="pending_charge", resource_id=row.pk, metadata={"source_module": row.source_module})


@transaction.atomic
def bill_again(*, charge: PendingCharge, quantity) -> PendingCharge:
    """A waiting copy of a billed charge whose whole invoice was cancelled by a credit note."""
    return PendingCharge.objects.create(
        tenant_id=charge.tenant_id, facility=charge.facility, patient_id=charge.patient_id, source_module=charge.source_module,
        source_type=charge.source_type, source_id=charge.source_id, charge_key=f"rebill-{charge.pk.hex}",
        service_code=charge.service_code, description=charge.description, quantity=quantity, unit_price=charge.unit_price,
        occurred_at=charge.occurred_at, replaces=charge)
