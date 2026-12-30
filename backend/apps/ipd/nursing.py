"""Ward care: vitals, fluids, shift handover, and medicines from order to dose."""
from datetime import time, timedelta

from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone

from apps.core.audit import record_security_event
from apps.emr import services as emr
from apps.identity.access import user_has_permission
from apps.identity.selectors import active_role_assignments
from apps.stores.models import InventoryItem

from .models import (
    BedStay, DoseRecord, FluidEntry, MedicationOrder, ShiftAcknowledgement, ShiftHandover, ShiftHandoverItem, Ward,
)
from .selectors import needs_second_nurse, slots, standing
from .services import (
    CLOCK_TOLERANCE, IpdConflict, IpdError, audit, correctable, hold_module, lock_admission, own_practitioner, past_time, required,
)

MODULE = "nursing"
Outcome = DoseRecord.Outcome
Schedule = MedicationOrder.Schedule


@transaction.atomic
def record_vitals(*, facility, admission_id, values, user, request=None):
    """Vitals live in the EMR; this only opens them to ward nurses, who hold no EMR write access."""
    admission = lock_admission(facility, admission_id)
    values = dict(values)
    vitals = emr.record_vitals(
        admission.encounter_id, recorded_by=user, taken_at=values.pop("taken_at", None), note=values.pop("note", ""),
        corrects_id=values.pop("corrects", None), values=values)
    audit(request, user, facility, "nursing.vitals.recorded", "vitals", vitals.pk, admission_id=str(admission.pk))
    return vitals


@transaction.atomic
def record_fluid(*, facility, admission_id, direction, kind, user, volume_ml=None, at=None, note="", corrects_id=None,
                 request=None, now=None):
    """One intake or output. A correction needs a reason; without a volume it withdraws the entry."""
    admission = lock_admission(facility, admission_id, must_be_open=corrects_id is None)
    corrects, note = correctable(admission.fluids.all(), corrects_id), note.strip()
    if corrects is None and not volume_ml:
        raise IpdError("Enter the volume in ml.")
    if corrects is not None and not note:
        raise IpdError("Give the reason for the correction.")
    entry = FluidEntry.objects.create(
        facility=facility, admission=admission, direction=direction, kind=kind, volume_ml=volume_ml or None, note=note,
        corrects=corrects, created_by=user,
        at=past_time(at or (corrects.at if corrects else None), now=now or timezone.now(), earliest=admission.admitted_at,
                     what="The time"))
    audit(request, user, facility, "nursing.fluid.recorded", "admission", admission.pk, correction=corrects is not None)
    return entry


# ---------------------------------------------------------------- shift handover

@transaction.atomic
def write_handover(*, facility, ward_id, shift, summary, user, items=(), request=None):
    """The outgoing nurse hands the ward over, with a line for each patient who needs one."""
    ward = Ward.objects.filter(pk=ward_id, facility=facility).first()
    if ward is None:
        raise IpdError("Choose a ward of this facility.")
    here = set(BedStay.objects.filter(bed__room__ward=ward, ended_at__isnull=True).values_list("admission_id", flat=True))
    ids = [item["admission_id"] for item in items]
    if len(set(ids)) != len(ids) or not set(ids) <= here:
        raise IpdError("List each patient once, and only patients who are on this ward now.")
    handover = ShiftHandover.objects.create(
        facility=facility, ward=ward, shift=required(shift, "Enter which shift is ending."),
        summary=required(summary, "Write the handover."), created_by=user)
    for item in items:
        ShiftHandoverItem.objects.create(
            facility=facility, handover=handover, admission_id=item["admission_id"],
            note=required(item["note"], "Write what to hand over for each patient listed."), created_by=user)
    audit(request, user, facility, "nursing.handover.written", "shift_handover", handover.pk, patients=len(ids))
    return handover


@transaction.atomic
def acknowledge_handover(*, facility, handover_id, user, note="", request=None):
    """The incoming nurse, signed in as themselves, accepts the ward."""
    handover = ShiftHandover.objects.select_for_update().filter(pk=handover_id, facility=facility).first()
    if handover is None:
        raise IpdError("Handover not found.")
    if handover.created_by_id == user.pk:
        raise IpdError("The incoming nurse acknowledges the handover, not the one who wrote it.")
    if ShiftAcknowledgement.objects.filter(handover=handover).exists():
        raise IpdConflict("This handover was already acknowledged.")
    ShiftAcknowledgement.objects.create(facility=facility, handover=handover, note=note.strip(), created_by=user)
    audit(request, user, facility, "nursing.handover.acknowledged", "shift_handover", handover.pk)
    return handover


# ---------------------------------------------------------------- medicine orders

def _dose_times(schedule, times):
    if schedule != Schedule.TIMES:
        if times:
            raise IpdError("Dose times are only for a medicine given at fixed times.")
        return []
    if not times:
        raise IpdError("Enter the times this medicine is given each day.")
    if len(set(times)) != len(times):
        raise IpdError("Each dose time can be listed once.")
    return sorted(value.strftime("%H:%M") if isinstance(value, time) else value for value in times)


@transaction.atomic
def order_medicine(*, facility, admission_id, user, drug_name, dose, route, schedule, dose_times=(), strength="",
                   instructions="", is_high_alert=False, is_controlled=False, item_id=None, starts_at=None, ends_at=None,
                   request=None, now=None):
    """The treating doctor orders a medicine for the ward. It is never edited afterwards."""
    doctor = own_practitioner(user, facility)
    hold_module(facility, MODULE)
    admission = lock_admission(facility, admission_id)
    if doctor.pk != admission.encounter.practitioner_id:
        raise IpdError("Only the treating doctor orders medicines. Take over the patient first.")
    now = now or timezone.now()
    starts_at = starts_at or now
    if starts_at < admission.admitted_at - CLOCK_TOLERANCE:
        raise IpdError("The order cannot start before the admission.")
    if ends_at is not None and ends_at <= max(starts_at, now):
        raise IpdError("The order must end after it starts, and in the future.")
    times, instructions = _dose_times(schedule, dose_times), instructions.strip()
    if schedule == Schedule.AS_NEEDED and not instructions:
        raise IpdError("Write when the medicine may be given and how often.")
    item = None
    if item_id is not None:
        item = InventoryItem.objects.filter(
            pk=item_id, facility=facility, is_active=True, category=InventoryItem.Category.DRUG).first()
        if item is None:
            raise IpdError("Choose a medicine from this hospital's list.")
        is_high_alert, is_controlled = is_high_alert or item.is_high_alert, is_controlled or item.is_narcotic
    if is_controlled:
        emr.check_controlled_prescriber(doctor, now)
    order = MedicationOrder.objects.create(
        facility=facility, admission=admission, prescriber=doctor, prescriber_council=doctor.council,
        prescriber_registration_no=doctor.registration_no, item=item, drug_name=required(drug_name, "Enter the medicine."),
        strength=strength.strip(), dose=required(dose, "Enter the dose."), route=route, schedule=schedule, dose_times=times,
        instructions=instructions, is_high_alert=is_high_alert, is_controlled=is_controlled, starts_at=starts_at, ends_at=ends_at,
        created_by=user)
    audit(request, user, facility, "nursing.order.created", "medication_order", order.pk, high_alert=is_high_alert)
    return order


def _lock_order(facility, order_id, *, must_be_open=True):
    admission_id = MedicationOrder.objects.filter(pk=order_id, facility=facility).values_list("admission_id", flat=True).first()
    if admission_id is None:
        raise IpdError("Medicine order not found.")
    admission = lock_admission(facility, admission_id, must_be_open=must_be_open)
    order = MedicationOrder.objects.select_for_update(of=("self",)).select_related("item").get(pk=order_id)
    order.admission = admission
    return order


@transaction.atomic
def stop_order(*, facility, order_id, reason, user, request=None, now=None):
    """Any registered doctor here may stop a medicine: stopping an unsafe one must not wait."""
    own_practitioner(user, facility)
    order = _lock_order(facility, order_id)
    if order.status == MedicationOrder.Status.STOPPED:
        raise IpdConflict("This order is already stopped.")
    order.stop_reason = required(reason, "Give the reason for stopping.")
    order.status, order.stopped_at, order.stopped_by = MedicationOrder.Status.STOPPED, now or timezone.now(), user
    order.save(update_fields=["status", "stopped_at", "stopped_by", "stop_reason"])
    audit(request, user, facility, "nursing.order.stopped", "medication_order", order.pk)
    return order


# ---------------------------------------------------------------- doses

def _nurses_at(user, facility) -> bool:
    """Nurses hold their role in a ward, so any of their own current assignments at this
    hospital counts: the only other nurse on a night shift may be on another ward."""
    departments = {row.department for row in active_role_assignments(user).filter(facility=facility)}
    return any(user_has_permission(user, "nursing.write", facility=facility, department=row) for row in departments)


def verify_second_nurse(*, facility, username, password, user, request=None):
    """A nurse of any department of this hospital signs in with their own password. A failure is recorded and never says
    which part was wrong. Runs outside the dose's transaction so the record survives."""
    nurse = get_user_model().objects.filter(username=username.strip()).first()
    if (nurse is None or not nurse.check_password(password) or nurse.pk == user.pk or not nurse.is_active
            or nurse.must_change_password
            or not _nurses_at(nurse, facility)):
        record_security_event(
            request=request, actor=user, facility=facility, action="nursing.dose.second_nurse_refused", result="failure",
            resource_type="user", resource_id=nurse.pk if nurse else "")
        raise IpdError("The second nurse could not be verified. They must be a different nurse of this hospital, "
                       "using their own username and password.")
    return nurse


def pharmacy_dispensing_hook(*, order, dose):
    """WHERE PHARMACY CONNECTS. Called once for every dose recorded as given, in the same
    transaction. Pharmacy will issue or reconcile the ward's stock here; until it is merged no
    stock moves and nothing is charged for the medicine."""


def record_dose(*, facility, order_id, outcome, user, seen_records, scheduled_for=None, acted_at=None, dose_given="", reason="",
                corrects_id=None, second_nurse=None, request=None, now=None):
    """Record what happened to a dose. `second_nurse` is {"username", "password"}."""
    verified_by = None
    if second_nurse:
        if not MedicationOrder.objects.filter(pk=order_id, facility=facility).exists():
            raise IpdError("Medicine order not found.")
        verified_by = verify_second_nurse(facility=facility, user=user, request=request, **second_nurse)
    return _record_dose(
        facility=facility, order_id=order_id, outcome=outcome, user=user, seen_records=seen_records, scheduled_for=scheduled_for,
        acted_at=acted_at, dose_given=dose_given.strip(), reason=reason.strip(), corrects_id=corrects_id,
        verified_by=verified_by, request=request, now=now or timezone.now())


def _check_slot(order, scheduled_for, now):
    """A dose of a fixed-time order belongs to one of its times, and cannot jump ahead."""
    if order.schedule != Schedule.TIMES:
        if scheduled_for is not None:
            raise IpdError("This medicine has no fixed dose times.")
        return
    if scheduled_for is None or scheduled_for not in slots(order, scheduled_for, scheduled_for + timedelta(seconds=1)):
        raise IpdError("Choose one of this order's dose times.")
    if slots(order, now, scheduled_for):
        raise IpdError("An earlier dose is still ahead. Record that one first.")


@transaction.atomic
def _record_dose(*, facility, order_id, outcome, user, seen_records, scheduled_for, acted_at, dose_given, reason, corrects_id,
                 verified_by, request, now):
    order = _lock_order(facility, order_id, must_be_open=corrects_id is None)
    records = list(order.doses.select_related("correction"))
    if seen_records != len(records):
        raise IpdConflict("Someone else recorded a dose of this medicine. Reload the chart before recording again.")
    corrects = correctable(order.doses.all(), corrects_id)
    if corrects is not None:
        scheduled_for, acted_at = corrects.scheduled_for, acted_at or corrects.acted_at
    else:
        if outcome == Outcome.ERROR:
            raise IpdError("Choose the record that was entered in error.")
        _check_slot(order, scheduled_for, now)
    if (outcome != Outcome.GIVEN or corrects) and not reason:
        raise IpdError("Give the reason.")
    acted_at = past_time(acted_at, now=now, earliest=order.admission.admitted_at, what="The time of the dose")

    # The same dose is never given twice. After held or refused it may still be given later.
    if order.schedule != Schedule.AS_NEEDED and outcome != Outcome.ERROR:
        others = [row for row in standing(records) if row.scheduled_for == scheduled_for and row != corrects]
        if any(row.outcome in (Outcome.GIVEN, Outcome.MISSED) for row in others):
            raise IpdConflict("This dose is already recorded. Correct that record if it is wrong.")
    if outcome == Outcome.GIVEN:
        if acted_at < order.starts_at - CLOCK_TOLERANCE:
            raise IpdError("The order had not started at that time.")
        ended = min((value for value in (order.stopped_at, order.ends_at) if value), default=None)
        if ended is not None and acted_at > ended:
            raise IpdConflict("The order had already ended at that time.")
        if needs_second_nurse(order) and verified_by is None:
            raise IpdError("This is a high-alert medicine: a second nurse must verify the dose with their own password.")
        dose_given = dose_given or order.dose
    elif dose_given or verified_by:
        raise IpdError("A dose amount and a second nurse belong only to a dose that was given.")
    dose = DoseRecord.objects.create(
        facility=facility, order=order, scheduled_for=scheduled_for, outcome=outcome, acted_at=acted_at, dose_given=dose_given,
        reason=reason, verified_by=verified_by, corrects=corrects, created_by=user)
    if outcome == Outcome.GIVEN:
        pharmacy_dispensing_hook(order=order, dose=dose)
    audit(request, user, facility, "nursing.dose.recorded", "medication_order", order.pk, outcome=outcome,
          correction=corrects is not None, verified_by=verified_by.pk if verified_by else None)
    return dose
