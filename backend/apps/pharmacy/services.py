"""Dispensing and return rules. Views only translate HTTP.

Lock order everywhere: patient, prescription, fulfilment, then per item (sorted): batches, item.
"""
from collections import Counter
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.charges.models import PendingCharge
from apps.charges.services import cancel_charge, capture_charge
from apps.core.audit import record_security_event
from apps.platform_ops.outbox import emit_event
from apps.core.modules import is_module_enabled
from apps.emr.models import Prescription
from apps.patients.models import Patient
from apps.stores.models import InventoryItem, StockBatch, StockLedger, Store
from apps.stores.services import available_batches, fefo_deduct, next_doc_number, post_movement

from . import narcotics, safety, selectors
from .models import (
    Dispense, DispenseLine, DispenseReturn, PatientAllergy, PrescriptionFulfilment, SafetyOverride,
)


class SafetyAlertsError(Exception):
    """Alerts without a reason. Nothing was dispensed."""

    def __init__(self, result):
        self.result = result
        super().__init__("Safety alerts need a decision before dispensing.")


def _lock_prescription(facility, prescription_id):
    """Hold the patient against a merge, and the prescription against its doctor cancelling it."""
    found = Prescription.objects.filter(pk=prescription_id, encounter__facility=facility).values("encounter__patient_id").first()
    if found is None:
        raise Prescription.DoesNotExist
    patient = Patient.objects.select_for_update(no_key=True).get(pk=found["encounter__patient_id"])
    prescription = Prescription.objects.select_for_update(of=("self",)).select_related(
        "encounter", "prescriber__staff").get(pk=prescription_id)
    fulfilment, _ = PrescriptionFulfilment.objects.get_or_create(
        prescription=prescription, defaults={"facility": facility, "patient": patient})
    fulfilment = PrescriptionFulfilment.objects.select_for_update().get(pk=fulfilment.pk)
    return prescription, patient, fulfilment


def _require_dispensable(prescription, patient, fulfilment=None):
    if prescription.status != Prescription.Status.ISSUED:
        raise ValidationError("This prescription was cancelled by the doctor and cannot be dispensed.")
    if patient.status in (Patient.Status.MERGED, Patient.Status.DECEASED):
        raise ValidationError(f"This patient record is {patient.status} and cannot receive medicines.")
    if fulfilment is not None and fulfilment.status == PrescriptionFulfilment.Status.CLOSED:
        raise ValidationError("The pharmacy closed this prescription. The doctor must issue a new one.")


def _pack_excess(name, line, remaining, controlled) -> Decimal:
    """How much one sealed pack (a 100 ml bottle) gives beyond what is left on the prescription.
    Only the last whole pack may go over, and never for a controlled drug."""
    each = line["prescribed_units_each"]
    excess = line["quantity"] * each - remaining
    sealed_pack = each > 1 and line["quantity"] == line["quantity"].to_integral_value()
    if excess <= 0 or (sealed_pack and not controlled and remaining > 0 and excess < each):
        return max(excess, Decimal("0"))
    raise ValidationError(
        f"{name}: {(excess + remaining).normalize():f} is more than the {remaining.normalize():f} left on the prescription.")


def build_plans(*, facility, store, prescription, lines):
    """Check each requested line against the prescription and the catalogue. Nothing is written."""
    if store.facility_id != facility.pk or store.kind != Store.Kind.PHARMACY or not store.is_active:
        raise ValidationError("Choose an active pharmacy store.")
    if not lines:
        raise ValidationError("Choose at least one medicine to dispense.")
    if max(Counter(line["prescription_item_id"] for line in lines).values()) > 1:
        raise ValidationError("Each prescription line can be dispensed once per hand-over.")
    rx_items = {row.pk: row for row in prescription.items.all()}
    items = {row.pk: row for row in InventoryItem.objects.filter(
        facility=facility, is_active=True, category=InventoryItem.Category.DRUG, pk__in=[line["item_id"] for line in lines])}
    totals = selectors.line_totals([prescription.pk])
    plans = []
    for line in lines:
        rx_item, item = rx_items.get(line["prescription_item_id"]), items.get(line["item_id"])
        if rx_item is None:
            raise ValidationError("That line is not on this prescription.")
        if item is None:
            raise ValidationError(f"Choose an active medicine from the catalogue for {rx_item.drug_name}.")
        remaining = selectors.remaining_quantity(rx_item, totals)
        controlled = rx_item.controlled or item.is_narcotic
        last_day = selectors.valid_until(prescription, controlled)
        if last_day < timezone.localdate():
            raise ValidationError(
                f"{rx_item.drug_name}: this prescription expired after {last_day}. The doctor must write a new one.")
        excess = _pack_excess(rx_item.drug_name, line, remaining, controlled)
        if controlled and line["prescribed_units_each"] < 1:
            # Otherwise "each tablet covers 0.1" would release ten times what the doctor prescribed.
            raise ValidationError(
                f"{rx_item.drug_name}: for a controlled drug one {item.issue_unit} must cover at least 1 of the prescribed quantity.")
        batch = None
        if line.get("batch_id"):
            batch = StockBatch.objects.filter(pk=line["batch_id"], facility=facility, item=item).first()
            if batch is None:
                raise ValidationError(f"That batch does not belong to {item.name}.")
        available = available_batches(facility=facility, store=store, item=item)
        name = safety.searchable(item.name, item.generic_name)
        plans.append({
            "rx_item": rx_item, "item": item, "batch": batch, "quantity": line["quantity"],
            "prescribed_units_each": line["prescribed_units_each"], "dose_amount": line.get("dose_amount"),
            "available": available, "remaining": remaining, "pack_excess": excess,
            # Free text against a catalogue: when the names do not meet, the pharmacist must say why.
            "is_substitution": bool(line.get("is_substitution")) or not safety.named_in(rx_item.drug_name, name),
            "is_batch_override": bool(batch and available and available[0][0].pk != batch.pk),
            "is_mismatch": rx_item.controlled != item.is_narcotic,
            "is_controlled": controlled,
            "substitution_reason": (line.get("substitution_reason") or "").strip(),
            "batch_override_reason": (line.get("batch_override_reason") or "").strip(),
            "controlled_mismatch_reason": (line.get("controlled_mismatch_reason") or "").strip(),
        })
    return plans


def _notices(plan) -> list[str]:
    """Things to look at that do not stop dispensing."""
    rx_item, item, notes = plan["rx_item"], plan["item"], []
    if rx_item.strength and safety.normalize(rx_item.strength) not in safety.normalize(item.name):
        notes.append(f"Prescribed strength is {rx_item.strength}. The catalogue name '{item.name}' does not show it: check the pack.")
    if plan["pack_excess"]:
        notes.append(f"Sealed pack: the patient gets {plan['pack_excess'].normalize():f} more than prescribed. "
                     "Check there is no smaller pack, and tell the patient how much to take.")
    if plan["prescribed_units_each"] < 1:
        covers = plan["quantity"] * plan["prescribed_units_each"]
        notes.append(f"You are giving {plan['quantity'].normalize():f} {item.issue_unit}, which covers only {covers.normalize():f} "
                     "of the prescribed quantity. Check this is right.")
    course_end = timezone.localdate() + timedelta(days=rx_item.duration_days)
    remaining = plan["quantity"]
    for batch, balance in ([row for row in plan["available"] if plan["batch"] is None or row[0].pk == plan["batch"].pk]):
        if remaining <= 0:
            break
        if batch.expiry_date and batch.expiry_date < course_end:
            notes.append(f"Batch {batch.batch_no} expires on {batch.expiry_date}, before the {rx_item.duration_days}-day course ends.")
        remaining -= balance
    if item.is_high_alert:
        notes.append("High-alert medicine: double-check drug, strength and quantity.")
    if item.is_lasa:
        notes.append("Looks or sounds like another medicine: read the full name.")
    return notes


def preview(*, facility, store, prescription, lines) -> dict:
    patient = prescription.encounter.patient
    _require_dispensable(prescription, patient, getattr(prescription, "fulfilment", None))
    plans = build_plans(facility=facility, store=store, prescription=prescription, lines=lines)
    result = safety.evaluate(facility=facility, prescription=prescription, patient=patient, plans=plans)
    result["lines"] = []
    for plan in plans:
        usable = [row for row in plan["available"] if plan["batch"] is None or row[0].pk == plan["batch"].pk]
        left, allocation = plan["quantity"], []
        for batch, balance in usable:
            if left <= 0:
                break
            take = min(left, balance)
            allocation.append({"batch_id": str(batch.pk), "batch_no": batch.batch_no, "quantity": str(take),
                               "expiry_date": batch.expiry_date.isoformat() if batch.expiry_date else None,
                               "unit_price": str(batch.mrp) if batch.mrp else None})
            left -= take
        result["lines"].append({
            "prescription_item_id": plan["rx_item"].pk, "allocation": allocation, "short_by": str(max(left, Decimal("0"))),
            "needs_substitution_reason": plan["is_substitution"], "needs_batch_reason": plan["is_batch_override"],
            "needs_mismatch_reason": plan["is_mismatch"], "notices": _notices(plan),
        })
    result["needs_witness"] = any(plan["is_controlled"] for plan in plans)
    return result


def _require_reasons(plan):
    name = plan["rx_item"].drug_name
    if plan["is_substitution"] and not plan["substitution_reason"]:
        raise ValidationError(f"{plan['item'].name} is not named as prescribed ({name}). Give the reason for the substitution.")
    if plan["is_batch_override"] and not plan["batch_override_reason"]:
        raise ValidationError(f"{name}: batch {plan['available'][0][0].batch_no} expires first. Give the reason for using another batch.")
    if plan["is_mismatch"] and not plan["controlled_mismatch_reason"]:
        doctor, stock = ("controlled", "not controlled") if plan["rx_item"].controlled else ("not controlled", "controlled")
        raise ValidationError(f"{name}: the doctor marked it {doctor} but the stock item is {stock}. Give the reason for going ahead.")


def _require_controlled_rules(facility, actor, witness, can_handle_controlled):
    if not is_module_enabled(facility, "narcotics"):
        raise ValidationError("Controlled drugs cannot be dispensed or returned while the narcotics module is off.")
    if not can_handle_controlled:
        raise ValidationError("You are not authorised to handle controlled drugs.")
    narcotics.require_two_people(actor, witness)


def _require_registered_prescriber(prescription):
    """EMR checks this only when the doctor ticked "controlled"; the stock item may say so instead."""
    if not prescription.prescriber_registration_no.strip():
        raise ValidationError("A controlled drug needs the doctor's council registration number on the prescription.")
    valid_until = prescription.prescriber.valid_until
    if valid_until and valid_until < timezone.localdate(prescription.issued_at):
        raise ValidationError("The doctor's council registration had expired when this controlled drug was prescribed.")


def _controlled_context(prescription, patient, witness):
    doctor = f"{prescription.prescriber.staff.full_name} ({prescription.prescriber_council} {prescription.prescriber_registration_no})"
    return {"witness": witness, "patient": patient, "prescription": prescription, "prescriber": doctor[:250]}


def _refresh_status(prescription, fulfilment):
    totals = selectors.line_totals([prescription.pk])
    done = all(selectors.remaining_quantity(row, totals) <= 0 for row in prescription.items.all())
    fulfilment.status = PrescriptionFulfilment.Status.COMPLETED if done else PrescriptionFulfilment.Status.OPEN
    fulfilment.save(update_fields=["status"])


@transaction.atomic
def dispense(*, facility, store, prescription_id, request_id, lines, overrides, actor, witness=None,
             can_override=False, can_handle_controlled=False, request=None) -> Dispense:
    prescription, patient, fulfilment = _lock_prescription(facility, prescription_id)
    done = Dispense.objects.filter(facility=facility, request_id=request_id).first()
    if done is not None:  # the same click, sent twice
        if done.prescription_id != prescription.pk:
            raise ValidationError("This request was already used for another prescription.")
        return done
    _require_dispensable(prescription, patient, fulfilment)
    plans = build_plans(facility=facility, store=store, prescription=prescription, lines=lines)
    plans.sort(key=lambda plan: str(plan["item"].pk))
    for plan in plans:
        # Read again under the lock: another dispenser may just have emptied the first batch.
        plan["available"] = available_batches(facility=facility, store=store, item=plan["item"], lock=True)
        plan["is_batch_override"] = bool(plan["batch"] and plan["available"] and plan["available"][0][0].pk != plan["batch"].pk)
        _require_reasons(plan)
    if any(plan["is_controlled"] for plan in plans):
        _require_controlled_rules(facility, actor, witness, can_handle_controlled)
        _require_registered_prescriber(prescription)
    else:
        witness = None

    result = safety.evaluate(facility=facility, prescription=prescription, patient=patient, plans=plans)
    reasons = {row["key"]: row["reason"].strip() for row in overrides}
    if any(not reasons.get(alert["key"]) for alert in result["alerts"]):
        raise SafetyAlertsError(result)
    if result["alerts"] and not can_override:
        raise ValidationError("You are not authorised to dispense despite a safety alert.")

    row = Dispense.objects.create(
        facility=facility, number=next_doc_number(facility, "DSP"), request_id=request_id, prescription=prescription,
        patient=patient, store=store, witness=witness, safety_checks=result["checks"], created_by=actor,
    )
    context = _controlled_context(prescription, patient, witness)
    for plan in plans:
        item, rx_item = plan["item"], plan["rx_item"]
        taken = fefo_deduct(
            facility=facility, store=store, item=item, qty_needed=plan["quantity"], batch=plan["batch"],
            movement_type=StockLedger.MovementType.DISPENSE, reference_type="dispense", reference_id=row.number,
            reason=plan["batch_override_reason"] if plan["is_batch_override"] else "", actor=actor, controlled=context,
        )
        for index, (batch, quantity, _cost) in enumerate(taken, start=1):
            line = DispenseLine(
                facility=facility, dispense=row, prescription_item=rx_item, item=item, batch=batch, quantity=quantity,
                prescribed_units_each=plan["prescribed_units_each"], unit_price=batch.mrp or None, created_by=actor,
                pack_excess=plan["pack_excess"] if index == len(taken) else Decimal("0"),
                is_substitution=plan["is_substitution"],
                substitution_reason=plan["substitution_reason"] if plan["is_substitution"] else "",
                batch_override_reason=plan["batch_override_reason"] if plan["is_batch_override"] else "",
                controlled_mismatch_reason=plan["controlled_mismatch_reason"] if plan["is_mismatch"] else "",
            )
            line.charge = capture_charge(
                facility=facility, patient=patient, source_module="pharmacy", source_type="dispense_line",
                source_id=line.pk, service_code=item.sku, description=f"{item.name} (batch {batch.batch_no})"[:250],
                quantity=quantity, unit_price=line.unit_price,
            )
            line.save()
    for alert in result["alerts"]:
        SafetyOverride.objects.create(
            facility=facility, dispense=row, prescription_item_id=alert["prescription_item_id"], kind=alert["kind"],
            alert_key=alert["key"], message=alert["message"], reason=reasons[alert["key"]], created_by=actor,
        )
    _refresh_status(prescription, fulfilment)
    record_security_event(
        request=request, actor=actor, facility=facility, action="pharmacy.dispensed", result="success",
        resource_type="dispense", resource_id=row.number,
        metadata={
            "store": store.code, "lines": len(plans), "witness_id": witness.pk if witness else None,
            "batch_overrides": sum(plan["is_batch_override"] for plan in plans),
            "substitutions": sum(plan["is_substitution"] for plan in plans),
            "sealed_pack_excess": sum(bool(plan["pack_excess"]) for plan in plans),
            "controlled_mismatches": sum(plan["is_mismatch"] for plan in plans),
            "safety_overrides": sorted(alert["kind"] for alert in result["alerts"]),
        },
    )
    emit_event(facility=facility, event_type="medication.dispensed", aggregate_type="dispense", aggregate_id=row.pk, payload={"number": row.number, "prescription_id": str(prescription.pk), "store": store.code, "lines": len(plans)})
    return row


@transaction.atomic
def close_prescription(*, facility, prescription_id, reason: str, actor, request=None) -> PrescriptionFulfilment:
    """The rest will not be dispensed here (bought outside, stopped by the doctor, never collected)."""
    if not reason.strip():
        raise ValidationError("Give a reason for closing the prescription.")
    prescription, _patient, fulfilment = _lock_prescription(facility, prescription_id)
    if prescription.status != Prescription.Status.ISSUED or fulfilment.status in selectors.FINISHED:
        raise ValidationError("This prescription is already finished.")
    fulfilment.status = PrescriptionFulfilment.Status.CLOSED
    fulfilment.close_reason, fulfilment.closed_at, fulfilment.closed_by = reason.strip(), timezone.now(), actor
    fulfilment.save()
    record_security_event(
        request=request, actor=actor, facility=facility, action="pharmacy.prescription.closed", result="success",
        resource_type="prescription", resource_id=prescription.pk,
    )
    return fulfilment


@transaction.atomic
def return_line(*, facility, line_id, request_id, quantity: Decimal, is_resaleable: bool, dispense_again: bool, reason: str,
                actor, witness=None, can_handle_controlled=False, can_credit=False, request=None) -> DispenseReturn:
    if not reason.strip():
        raise ValidationError("Give a reason for the return.")
    line = DispenseLine.objects.select_related("dispense__store", "item", "batch").get(pk=line_id, facility=facility)
    prescription, patient, fulfilment = _lock_prescription(facility, line.dispense.prescription_id)
    done = DispenseReturn.objects.filter(facility=facility, request_id=request_id).first()
    if done is not None:
        if done.dispense_line_id != line.pk:
            raise ValidationError("This request was already used for another return.")
        return done
    earlier = list(line.returns.order_by("created_at", "id"))
    kept = line.quantity - sum((row.quantity for row in earlier), Decimal("0"))
    if quantity <= 0 or quantity > kept:
        raise ValidationError(f"The patient has {kept.normalize():f} left from this line. Return that much or less.")
    if is_resaleable and line.batch.expiry_date and line.batch.expiry_date < timezone.localdate():
        raise ValidationError(f"Batch {line.batch.batch_no} has expired and cannot go back on the shelf. Mark it as not resaleable.")
    if dispense_again:
        _require_dispensable(prescription, patient, fulfilment)
    if line.item.is_narcotic:
        _require_controlled_rules(facility, actor, witness, can_handle_controlled)
    else:
        witness = None

    # The line's live charge is the last replacement, or the original.
    charge_id = earlier[-1].replacement_charge_id if earlier else line.charge_id
    charge = PendingCharge.objects.select_for_update().get(pk=charge_id, facility=facility)
    while (again := PendingCharge.objects.select_for_update().filter(replaces=charge).first()) is not None:
        charge = again  # its invoice was cancelled and it was billed again
    if charge.status == PendingCharge.Status.BILLED and not can_credit:
        raise ValidationError(f"This medicine is already billed ({charge.billed_reference}). Billing must refund it.")
    number = next_doc_number(facility, "RTN")
    replacement = None
    credit_note = None
    refund = None
    if charge.status == PendingCharge.Status.PENDING:
        cancel_charge(facility=facility, charge_id=charge.pk, reason=f"Medicine returned ({number})", actor=actor, request=request)
        if kept > quantity:
            replacement = capture_charge(
                facility=facility, patient=charge.patient, source_module="pharmacy", source_type="dispense_line",
                source_id=line.pk, charge_key=f"after_return_{len(earlier) + 1}", service_code=charge.service_code,
                description=charge.description, quantity=kept - quantity, unit_price=charge.unit_price,
                occurred_at=charge.occurred_at,
            )
        from apps.billing.invoices import sync_draft_after_return
        sync_draft_after_return(facility=facility, charge=charge, replacement=replacement, user=actor, request=request)
    else:
        if charge.status == PendingCharge.Status.BILLED:
            from apps.billing.base import BillingConflict, BillingError
            from apps.billing.invoices import settle_returned_charge
            try:
                credit_note, refund = settle_returned_charge(
                    facility=facility, charge=charge, quantity=quantity,
                    reason=f"Medicine returned ({number})", user=actor, request=request,
                )
            except (BillingError, BillingConflict) as exc:
                raise ValidationError(str(exc)) from exc
        if kept > quantity:
            replacement = charge  # the same charge stays, credited or cancelled: charge nothing new
    row = DispenseReturn.objects.create(
        facility=facility, number=number, request_id=request_id, dispense_line=line, quantity=quantity,
        is_resaleable=is_resaleable, dispense_again=dispense_again, reason=reason.strip(), witness=witness,
        replacement_charge=replacement, credit_note=credit_note, refund=refund, created_by=actor,
    )
    context = _controlled_context(prescription, patient, witness)
    if is_resaleable:
        post_movement(
            facility=facility, store=line.dispense.store, item=line.item, batch=line.batch,
            movement_type=StockLedger.MovementType.RETURN_IN, qty_delta=quantity, unit_cost=line.batch.unit_cost,
            reference_type="dispense_return", reference_id=number, reason=reason.strip(), actor=actor, controlled=context,
        )
    elif line.item.is_narcotic:
        narcotics.register_return_for_destruction(
            line=line, quantity=quantity, reference=number, reason=reason.strip(), actor=actor, context=context)
    if dispense_again:
        _refresh_status(prescription, fulfilment)
    record_security_event(
        request=request, actor=actor, facility=facility, action="pharmacy.returned", result="success",
        resource_type="dispense_return", resource_id=number,
        metadata={"dispense": line.dispense.number, "resaleable": is_resaleable, "dispense_again": dispense_again,
                  "witness_id": witness.pk if witness else None},
    )
    return row


# ---------------------------------------------------------------- facility-entered facts

@transaction.atomic
def record_allergy(*, facility, patient, data, actor, request=None) -> PatientAllergy:
    """Add one allergy, or state that the patient has none known. The newest statement wins."""
    Patient.objects.select_for_update(no_key=True).get(pk=patient.pk)
    current = safety.active_allergies(patient)
    if data["none_known"]:
        if any(not row.none_known for row in current):
            raise ValidationError("This patient has recorded allergies. Retire them first if they are wrong.")
        if current:
            raise ValidationError("'No known allergies' is already recorded.")
    else:
        if any(safety.normalize(row.substance) == safety.normalize(data["substance"]) for row in current):
            raise ValidationError(f"An allergy to {data['substance']} is already recorded.")
        for row in current:
            if row.none_known:
                retire_fact(row, facility=facility, reason="An allergy was recorded", actor=actor, request=request)
    row = PatientAllergy.objects.create(facility=facility, patient=patient, created_by=actor, **data)
    record_security_event(
        request=request, actor=actor, facility=facility, action="pharmacy.allergy.recorded", result="success",
        resource_type="patient_allergy", resource_id=row.pk,
    )
    return row


@transaction.atomic
def retire_fact(row, *, facility, reason: str, actor, request=None):
    if not reason.strip():
        raise ValidationError("Give a reason.")
    row = type(row).objects.select_for_update().get(pk=row.pk, facility=facility)
    if row.retired_at is not None:
        raise ValidationError("This entry is already retired.")
    row.retired_at, row.retired_by, row.retire_reason = timezone.now(), actor, reason.strip()
    row.save(update_fields=["retired_at", "retired_by", "retire_reason"])
    record_security_event(
        request=request, actor=actor, facility=facility, action=f"pharmacy.{row._meta.model_name}.retired",
        result="success", resource_type=row._meta.model_name, resource_id=row.pk,
    )
    return row


@transaction.atomic
def add_rule(model, *, facility, data, actor, request=None):
    row = model.objects.create(facility=facility, created_by=actor, **data)
    record_security_event(
        request=request, actor=actor, facility=facility, action=f"pharmacy.{row._meta.model_name}.added",
        result="success", resource_type=row._meta.model_name, resource_id=row.pk,
    )
    return row
