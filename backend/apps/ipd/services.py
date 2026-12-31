"""Beds, admissions and transfers. Views only translate HTTP.

Lock order everywhere: patient, ER visit and request, admission, encounter, then beds in
primary key order (patient merge takes the patient, then the rest without waiting).
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.audit import record_security_event
from apps.core.models import Facility, FacilityModule
from apps.core.modules import is_module_enabled
from apps.emergency import services as emergency
from apps.emergency.selectors import has_open_visit, pending_admission_requests
from apps.emr import services as emr
from apps.emr.models import Encounter
from apps.identity.selectors import practitioner_for_user
from apps.patients.models import Patient
from apps.patients.services import is_deceased

from .models import (
    Admission, AdmissionParticulars, Bed, BedChargeRule, BedClass, BedEvent, BedReservation, BedStay, ChecklistItem,
    DoctorHandover, Room, Ward, WardNote,
)
from .selectors import charge_rule

MODULE = "ipd"
CLOCK_TOLERANCE = timedelta(minutes=5)  # typed times have no seconds, and clocks differ


class IpdError(Exception):
    """An inpatient rule said no."""


class IpdConflict(IpdError):
    """Someone else got there first, or the record has moved on."""


def audit(request, user, facility, action, resource_type, resource_id, **metadata):
    record_security_event(
        request=request, actor=user, facility=facility, action=action, result="success",
        resource_type=resource_type, resource_id=resource_id, metadata=metadata)


def required(value, message):
    value = (value or "").strip()
    if not value:
        raise IpdError(message)
    return value


def past_time(value, *, now, earliest, what):
    """When something happened: now if not given, never in the future or before the admission."""
    value = value or now
    if value > now + CLOCK_TOLERANCE:
        raise IpdError(f"{what} cannot be in the future.")
    if value < earliest - CLOCK_TOLERANCE:
        raise IpdError(f"{what} cannot be before the admission.")
    return value


def hold_module(facility, module):
    """Keep the module from being switched off until this transaction ends."""
    from apps.scheduling.services import _share_lock
    _share_lock(Facility, facility.pk)
    for pk in FacilityModule.objects.filter(facility=facility, module_id=module).values_list("pk", flat=True):
        _share_lock(FacilityModule, pk)
    if not is_module_enabled(facility, module):
        raise IpdError(f"The {module} module is switched off.")


def lock_admission(facility, admission_id, *, must_be_open=True):
    patient_id = Admission.objects.filter(pk=admission_id, facility=facility).values_list("patient_id", flat=True).first()
    if patient_id is None:
        raise IpdError("Admission not found.")
    patient = Patient.objects.select_for_update().get(pk=patient_id)
    admission = Admission.objects.select_for_update(of=("self",)).select_related("encounter").get(pk=admission_id)
    admission.patient = patient
    if must_be_open and admission.status != Admission.Status.ADMITTED:
        raise IpdConflict(f"Admission {admission.encounter.number} is already closed.")
    return admission


def own_practitioner(user, facility):
    practitioner = practitioner_for_user(user, facility)
    if practitioner is None:
        raise IpdError("Only a doctor with a current practitioner registration here can do this.")
    return practitioner


# ---------------------------------------------------------------- setup

@transaction.atomic
def save_charge_rule(*, facility, user, unit, move_rule, cutoff_hour=None, request=None):
    if (unit == BedChargeRule.Unit.DAY_CUTOFF) != (cutoff_hour is not None):
        raise IpdError("Give the hour a new bed day starts when, and only when, beds are charged per day from a fixed hour.")
    rule = BedChargeRule.objects.create(
        facility=facility, unit=unit, move_rule=move_rule, cutoff_hour=cutoff_hour, created_by=user)
    audit(request, user, facility, "ipd.charge_rule.saved", "bed_charge_rule", rule.pk, unit=unit, cutoff_hour=cutoff_hour,
          move_rule=move_rule)
    return rule


PLACES = {"ward": Ward, "room": Room, "bed_class": BedClass, "bed": Bed, "checklist_item": ChecklistItem}


@transaction.atomic
def save_place(*, facility, user, kind, pk=None, request=None, **fields):
    """Add or change a ward, room, bed class, bed or checklist line."""
    model = PLACES[kind]
    label = kind.replace("_", " ")
    if pk is None:
        row = model(facility=facility, created_by=user, **({"status_since": timezone.now()} if kind == "bed" else {}))
    else:
        row = model.objects.select_for_update().filter(pk=pk, facility=facility).first()
        if row is None:
            raise IpdError(f"This {label} was not found.")
    for name, parent, choice in (("ward_id", Ward, "ward"), ("room_id", Room, "room"), ("bed_class_id", BedClass, "bed class")):
        if name in fields and not parent.objects.filter(pk=fields[name], facility=facility).exists():
            raise IpdError(f"Choose a {choice} of this facility.")
    if "bed_class_id" in fields and not BedClass.objects.filter(pk=fields["bed_class_id"], is_active=True).exists():
        raise IpdError("This bed class is no longer in use.")
    if kind == "bed" and pk is not None and row.status in (Bed.Status.OCCUPIED, Bed.Status.RESERVED):
        if fields.get("is_active") is False:
            raise IpdConflict("This bed is occupied or reserved. Free it before taking it out of use.")
        if fields.get("bed_class_id", row.bed_class_id) != row.bed_class_id:
            raise IpdConflict("Change the bed class when the bed is free: the patient is charged for the current one.")
    if kind == "bed_class" and fields.get("is_active") is False and row.beds.filter(is_active=True).exists():
        raise IpdConflict("Beds in use still have this class.")
    for name, value in fields.items():
        setattr(row, name, value.strip() if isinstance(value, str) else value)
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        raise IpdConflict(f"This {label} code is empty or already exists.") from None
    audit(request, user, facility, f"ipd.{kind}.saved", kind, row.pk, fields=sorted(fields))
    return row


# ---------------------------------------------------------------- bed states

S = Bed.Status
TRANSITIONS = {
    S.AVAILABLE: {S.RESERVED, S.OCCUPIED, S.BLOCKED},
    S.RESERVED: {S.AVAILABLE, S.OCCUPIED},
    S.OCCUPIED: {S.VACATED},
    S.VACATED: {S.AVAILABLE, S.BLOCKED},
    S.BLOCKED: {S.AVAILABLE},
}


def lock_beds(facility, *bed_ids):
    beds = {bed.pk: bed for bed in Bed.objects.select_for_update(of=("self",)).select_related("room__ward", "bed_class")
            .filter(pk__in=bed_ids, facility=facility).order_by("pk")}
    if len(beds) != len(set(bed_ids)):
        raise IpdError("Choose a bed of this facility.")
    return beds


def _set_bed(bed, status, *, user, request, now, reason="", admission=None):
    """The only way a bed changes state. The caller holds the bed's lock."""
    if status not in TRANSITIONS[bed.status]:
        raise IpdConflict(f"Bed {bed.code} is {bed.get_status_display().lower()}.")
    previous = bed.status
    bed.status, bed.status_since = status, now
    bed.blocked_reason = reason if status == S.BLOCKED else ""
    bed.save(update_fields=["status", "status_since", "blocked_reason"])
    BedEvent.objects.create(
        facility=bed.facility, bed=bed, from_status=previous, to_status=status, reason=reason, admission=admission, at=now,
        created_by=user)
    if status == S.VACATED and is_module_enabled(bed.facility, "housekeeping"):
        from apps.support.services import create_vacated_bed_cleaning_task
        create_vacated_bed_cleaning_task(bed=bed, user=user, now=now, reason=reason)
    audit(request, user, bed.facility, "ipd.bed.status_changed", "bed", bed.pk, before=previous, after=status)


@transaction.atomic
def block_bed(*, facility, bed_id, reason, user, request=None, now=None):
    bed = lock_beds(facility, bed_id)[bed_id]
    _set_bed(bed, S.BLOCKED, user=user, request=request, now=now or timezone.now(),
             reason=required(reason, "Give the reason for blocking the bed."))
    return bed


@transaction.atomic
def free_bed(*, facility, bed_id, expected, user, request=None, now=None):
    """Cleaned (from vacated) or unblocked (from blocked). A reserved bed is released instead."""
    bed = lock_beds(facility, bed_id)[bed_id]
    if bed.status != expected:
        raise IpdConflict(f"Bed {bed.code} is {bed.get_status_display().lower()}.")
    _set_bed(bed, S.AVAILABLE, user=user, request=request, now=now or timezone.now(),
             reason="Cleaned" if expected == S.VACATED else "Unblocked")
    return bed


def _lock_patient(facility, patient):
    patient = Patient.objects.select_for_update().get(pk=patient.pk)
    if patient.registered_facility_id != facility.pk or patient.status == Patient.Status.MERGED or patient.is_restricted:
        raise IpdError("Patient not found at this facility.")
    if is_deceased(patient):
        raise IpdError("This patient is recorded as deceased.")
    return patient


@transaction.atomic
def reserve_bed(*, facility, bed_id, patient, user, note="", request=None, now=None):
    hold_module(facility, MODULE)
    patient = _lock_patient(facility, patient)
    if BedReservation.objects.filter(patient=patient, status=BedReservation.Status.ACTIVE).exists():
        raise IpdConflict("This patient already has a reserved bed. Release it first.")
    bed = lock_beds(facility, bed_id)[bed_id]
    if not bed.is_active:
        raise IpdError(f"Bed {bed.code} is out of use.")
    _set_bed(bed, S.RESERVED, user=user, request=request, now=now or timezone.now())
    return BedReservation.objects.create(facility=facility, bed=bed, patient=patient, note=note.strip(), created_by=user)


@transaction.atomic
def release_bed(*, facility, bed_id, user, request=None, now=None):
    found = BedReservation.objects.filter(bed_id=bed_id, facility=facility, status=BedReservation.Status.ACTIVE).first()
    if found is None:
        raise IpdConflict("This bed is not reserved.")
    Patient.objects.select_for_update().get(pk=found.patient_id)
    bed = lock_beds(facility, bed_id)[bed_id]
    reservation = BedReservation.objects.select_for_update().get(pk=found.pk)
    if reservation.status != BedReservation.Status.ACTIVE:
        raise IpdConflict("This bed is not reserved.")
    end_reservation(reservation, bed, user=user, request=request, now=now or timezone.now())
    return bed


def end_reservation(reservation, bed, *, user, request, now):
    """The patient no longer needs the bed held. The caller holds the patient's and bed's locks."""
    _set_bed(bed, S.AVAILABLE, user=user, request=request, now=now, reason="Reservation released")
    reservation.status, reservation.ended_at = BedReservation.Status.RELEASED, now
    reservation.save(update_fields=["status", "ended_at"])


def active_reservation(patient):
    return BedReservation.objects.filter(patient=patient, status=BedReservation.Status.ACTIVE).first()


def _occupy(admission, bed_id, *, user, request, now, reason="", leaving=None):
    """Put the patient on the bed, ending their stay on the one they leave. A reserved bed is
    only for the patient it is held for; a reservation they no longer need is released."""
    facility, patient = admission.facility, admission.patient
    reservation = active_reservation(patient)
    ids = {bed_id, *([leaving.bed_id] if leaving else []), *([reservation.bed_id] if reservation else [])}
    beds = lock_beds(facility, *ids)
    bed = beds[bed_id]
    if not bed.is_active:
        raise IpdError(f"Bed {bed.code} is out of use.")
    if bed.status == S.RESERVED and (reservation is None or reservation.bed_id != bed.pk):
        raise IpdConflict(f"Bed {bed.code} is reserved for another patient.")
    if bed.status not in (S.AVAILABLE, S.RESERVED):
        raise IpdConflict(f"Bed {bed.code} is {bed.get_status_display().lower()}. Choose another bed.")
    if leaving is not None:
        end_stay(leaving, beds[leaving.bed_id], user=user, request=request, now=now, reason=reason)
    _set_bed(bed, S.OCCUPIED, user=user, request=request, now=now, reason=reason, admission=admission)
    if reservation is not None and reservation.bed_id == bed.pk:
        reservation.status, reservation.ended_at = BedReservation.Status.USED, now
        reservation.save(update_fields=["status", "ended_at"])
    elif reservation is not None:
        end_reservation(reservation, beds[reservation.bed_id], user=user, request=request, now=now)
    return BedStay.objects.create(
        facility=facility, admission=admission, bed=bed, bed_class=bed.bed_class, started_at=now, reason=reason, created_by=user)


def end_stay(stay, bed, *, user, request, now, reason=""):
    stay.ended_at = max(now, stay.started_at)
    stay.save(update_fields=["ended_at"])
    _set_bed(bed, S.VACATED, user=user, request=request, now=now, reason=reason, admission=stay.admission)


def current_stay(admission):
    return BedStay.objects.select_for_update().get(admission=admission, ended_at__isnull=True)


# ---------------------------------------------------------------- admission

def _source(facility, patient, admission_request_id, opd_encounter_id):
    """Where the admission comes from, checked. The caller holds the patient's lock."""
    if admission_request_id and opd_encounter_id:
        raise IpdError("An admission comes from one place: the emergency request or the OPD visit.")
    waiting = pending_admission_requests(facility, [patient]).first()
    if waiting is not None and waiting.pk != admission_request_id:
        raise IpdConflict("Emergency has asked to admit this patient. Admit them from that request.")
    if admission_request_id:
        return {"source": Admission.Source.EMERGENCY, "admission_request_id": admission_request_id}
    if opd_encounter_id:
        encounter = Encounter.objects.filter(
            pk=opd_encounter_id, facility=facility, patient=patient, encounter_type=Encounter.Type.OPD,
        ).exclude(status=Encounter.Status.CANCELLED).first()
        if encounter is None:
            raise IpdError("Choose an OPD visit of this patient.")
        if Admission.objects.filter(opd_encounter=encounter).exclude(status=Admission.Status.CANCELLED).exists():
            raise IpdConflict("The patient was already admitted from this OPD visit.")
        return {"source": Admission.Source.OPD, "opd_encounter": encounter}
    return {"source": Admission.Source.DIRECT}


@transaction.atomic
def admit(*, facility, patient, bed_id, department, doctor, diagnosis, user, particulars=None,
          admission_request_id=None, opd_encounter_id=None, request=None, now=None):
    """Open the admission, its IP encounter and number, and take the bed, all together.
    Payment is never checked."""
    hold_module(facility, MODULE)
    rule = charge_rule(facility)
    if rule is None:
        raise IpdError("Choose how bed days are charged in Inpatient setup before admitting patients.")
    diagnosis = required(diagnosis, "Write the diagnosis or reason for admission.")
    if department is None or department.facility_id != facility.pk or not department.is_active:
        raise IpdError("Choose an active department of this facility.")
    if doctor is None or practitioner_for_user(doctor.staff.user, facility) != doctor:
        raise IpdError("Choose a doctor with a current registration at this facility.")
    patient = _lock_patient(facility, patient)
    if Admission.objects.filter(patient=patient, status=Admission.Status.ADMITTED).exists():
        raise IpdConflict("This patient is already admitted.")
    if has_open_visit(patient):
        raise IpdConflict("This patient is still in Emergency. The emergency doctor requests the admission there first.")
    source = _source(facility, patient, admission_request_id, opd_encounter_id)
    now = now or timezone.now()
    if admission_request_id:
        emergency.accept_admission_request(
            facility=facility, request_id=admission_request_id, patient=patient, user=user, request=request, now=now)
    encounter = emr.open_direct_encounter(
        facility=facility, department=department, patient=patient, encounter_type=Encounter.Type.IPD, practitioner=doctor, now=now)
    admission = Admission.objects.create(
        facility=facility, encounter=encounter, patient=patient, admitting_doctor=doctor, diagnosis=diagnosis,
        charge_rule=rule, admitted_at=now, created_by=user, **source)
    _occupy(admission, bed_id, user=user, request=request, now=now)
    DoctorHandover.objects.create(facility=facility, admission=admission, practitioner=doctor, at=now, created_by=user)
    if particulars:
        _add_particulars(admission, particulars, user)
    audit(request, user, facility, "ipd.admission.created", "admission", admission.pk, number=encounter.number,
          source=admission.source)
    return admission


def _add_particulars(admission, fields, user):
    fields = {name: value.strip() if isinstance(value, str) else value for name, value in fields.items()}
    if any(fields.get(name) for name in ("consent_treatment", "consent_share_information", "consent_estimate")) \
            and not fields.get("consent_by"):
        raise IpdError("Enter who signed the consent.")
    if fields.get("consent_estimate") and fields.get("estimate_amount") is None:
        raise IpdError("Enter the estimated amount that was accepted.")
    if fields.get("estimate_amount") is not None and fields["estimate_amount"] <= 0:
        raise IpdError("The estimated amount must be more than zero.")
    return AdmissionParticulars.objects.create(facility=admission.facility, admission=admission, created_by=user, **fields)


@transaction.atomic
def save_particulars(*, facility, admission_id, fields, user, request=None):
    """Attendant, consent and estimate as they stand now. Earlier versions are kept."""
    row = _add_particulars(lock_admission(facility, admission_id), fields, user)
    audit(request, user, facility, "ipd.particulars.saved", "admission", admission_id)
    return row


@transaction.atomic
def cancel_admission(*, facility, admission_id, reason, user, request=None, now=None):
    """Undo an admission registered by mistake, before any care is recorded. No bed charge is
    made, the bed is cleaned as usual, and an emergency request waits again."""
    from apps.icu.selectors import care_recorded
    admission = lock_admission(facility, admission_id)
    reason = required(reason, "Give a reason for cancelling.")[:200]
    if (admission.notes.exists() or admission.fluids.exists() or admission.medication_orders.exists()
            or admission.bed_stays.count() > 1 or admission.doctor_history.count() > 1
            or admission.checklist_ticks.exists() or hasattr(admission, "summary")
            or admission.operations.exists() or care_recorded(admission)):
        raise IpdConflict(emr.RECORDED)
    now = now or timezone.now()
    try:
        emr.cancel_direct_encounter(admission.encounter_id, reason=reason, now=now)
    except emr.CareRecorded as problem:
        raise IpdConflict(str(problem)) from problem
    leave_bed(admission, user=user, request=request, now=now, reason="Admission cancelled")
    admission.status, admission.closed_at, admission.cancel_reason = Admission.Status.CANCELLED, now, reason
    admission.save(update_fields=["status", "closed_at", "cancel_reason"])
    if admission.admission_request_id:
        emergency.reopen_admission_request(
            facility=facility, request_id=admission.admission_request_id, user=user, request=request)
    audit(request, user, facility, "ipd.admission.cancelled", "admission", admission.pk)
    return admission


def leave_bed(admission, *, user, request, now, reason):
    """The patient leaves the ward: their bed needs cleaning, a bed held for them is released."""
    stay, reservation = current_stay(admission), active_reservation(admission.patient)
    beds = lock_beds(admission.facility, stay.bed_id, *([reservation.bed_id] if reservation else []))
    end_stay(stay, beds[stay.bed_id], user=user, request=request, now=now, reason=reason)
    if reservation is not None:
        end_reservation(reservation, beds[reservation.bed_id], user=user, request=request, now=now)


@transaction.atomic
def transfer(*, facility, admission_id, bed_id, reason, user, request=None, now=None):
    """Move to another bed or ward. The old bed needs cleaning before the next patient."""
    admission = lock_admission(facility, admission_id)
    reason = required(reason, "Give the reason for the transfer.")
    leaving = current_stay(admission)
    if leaving.bed_id == bed_id:
        raise IpdConflict("The patient is already on this bed.")
    stay = _occupy(admission, bed_id, user=user, request=request, now=now or timezone.now(), reason=reason, leaving=leaving)
    audit(request, user, facility, "ipd.admission.transferred", "admission", admission.pk,
          from_bed=str(leaving.bed_id), to_bed=str(bed_id))
    return stay


@transaction.atomic
def take_over(*, facility, admission_id, reason, user, request=None, now=None):
    """The signed-in doctor becomes the treating doctor."""
    practitioner = own_practitioner(user, facility)
    admission = lock_admission(facility, admission_id)
    previous = admission.encounter.practitioner_id
    if previous == practitioner.pk:
        return admission
    reason = required(reason, "Give the reason for taking over this patient.")
    now = now or timezone.now()
    admission.encounter = emr.assign_practitioner(admission.encounter_id, practitioner=practitioner, now=now)
    DoctorHandover.objects.create(
        facility=facility, admission=admission, practitioner=practitioner, reason=reason, at=now, created_by=user)
    audit(request, user, facility, "ipd.admission.doctor_changed", "admission", admission.pk,
          practitioner_id=practitioner.pk, previous_practitioner_id=previous)
    return admission


# ---------------------------------------------------------------- notes (rounds and nursing)

@transaction.atomic
def add_note(*, facility, admission_id, kind, text, user, plan="", noted_at=None, corrects_id=None, request=None, now=None):
    """Add a round note (any registered doctor here) or a nursing note. A correction replaces a
    note of the same kind, also after the patient has left."""
    practitioner = own_practitioner(user, facility) if kind == WardNote.Kind.ROUND else None
    admission = lock_admission(facility, admission_id, must_be_open=corrects_id is None)
    corrects = correctable(admission.notes.filter(kind=kind), corrects_id)
    note = WardNote.objects.create(
        facility=facility, admission=admission, kind=kind, practitioner=practitioner,
        text=required(text, "Write the note."), plan=plan.strip(), corrects=corrects, created_by=user,
        noted_at=past_time(noted_at or (corrects.noted_at if corrects else None), now=now or timezone.now(),
                           earliest=admission.admitted_at, what="The time of the note"))
    audit(request, user, facility, f"{'ipd.round' if practitioner else 'nursing'}.note.added", "admission", admission.pk,
          correction=corrects is not None)
    return note


def correctable(rows, corrects_id):
    """The record being corrected: of this patient, and not corrected before."""
    if corrects_id is None:
        return None
    row = rows.filter(pk=corrects_id).first()
    if row is None:
        raise IpdError("The entry being corrected was not found.")
    if hasattr(row, "correction"):
        raise IpdConflict("This entry was already corrected. Correct the newest one instead.")
    return row
