"""Operating theatre rules. Views only translate HTTP.

Lock order: facility and module, patient, operation, then every theatre of the facility.
Bookings hold all theatres, so they take turns: that is what keeps a surgeon or anaesthetist
out of two overlapping operations, whichever role they have in each.
"""
import math
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.charges.models import PendingCharge
from apps.charges.services import cancel_charge, capture_charge
from apps.core.modules import is_module_enabled
from apps.core.services import next_number
from apps.emergency.selectors import has_open_visit
from apps.emr.bsdate import bs_year
from apps.identity.selectors import practitioner_for_user
from apps.ipd.services import (
    CLOCK_TOLERANCE, IpdConflict as OtConflict, IpdError as OtError, _lock_patient, audit, correctable, hold_module,
    own_practitioner, required,
)
from apps.patients.models import Patient
from apps.patients.services import is_deceased
from apps.stores.models import StockBatch

from .models import (
    BookingChange, ChecklistAnswer, ChecklistLine, ChecklistRecord, Implant, Operation, OperationConsent, OperationNote,
    OperationNoteAddendum, OperationNoteVersion, OperationReturn, Procedure, Stage, Theatre, TheatreChargeRule, TheatreEntry,
)
from .selectors import NOTE_FIELDS, charge_rule, consent_problem, missing_setup, open_admission, pre_op_record

MODULE = "ot"
S = Operation.Status
LONGEST = timedelta(hours=24)
SIGN_IN_WINDOW = timedelta(hours=12)


def lock_operation(facility, operation_id, *statuses, action="do this"):
    patient_id = Operation.objects.filter(pk=operation_id, facility=facility).values_list("patient_id", flat=True).first()
    if patient_id is None:
        raise OtError("Operation not found.")
    patient = Patient.objects.select_for_update().get(pk=patient_id)
    operation = Operation.objects.select_for_update(of=("self",)).select_related(
        "theatre", "procedure", "charge_rule", "admission").get(pk=operation_id)
    operation.patient = patient
    if statuses and operation.status not in statuses:
        raise OtConflict(f"You cannot {action} now. {operation.number}: {operation.get_status_display().lower()}.")
    return operation


def lock_theatres(facility):
    return {row.pk: row for row in Theatre.objects.select_for_update().filter(facility=facility).order_by("pk")}


def moment(value, *, now, earliest, what, after):
    """When something happened: now if not given, never in the future or before what it follows.
    Typed times have no seconds, so a few minutes too early become the earliest time itself."""
    value = value or now
    if value > now + CLOCK_TOLERANCE:
        raise OtError(f"{what} cannot be in the future.")
    if value < earliest - CLOCK_TOLERANCE:
        raise OtError(f"{what} cannot be before {after}.")
    return max(min(value, now), earliest)


# ---------------------------------------------------------------- setup

@transaction.atomic
def save_charge_rule(*, facility, user, block_minutes, request=None):
    rule = TheatreChargeRule.objects.create(facility=facility, block_minutes=block_minutes, created_by=user)
    audit(request, user, facility, "ot.charge_rule.saved", "theatre_charge_rule", rule.pk, block_minutes=block_minutes)
    return rule


SETUP = {"theatre": Theatre, "procedure": Procedure, "checklist_line": ChecklistLine}


@transaction.atomic
def save_setup(*, facility, user, kind, pk=None, request=None, **fields):
    """Add or change a theatre, procedure or checklist line."""
    model, label = SETUP[kind], kind.replace("_", " ")
    if pk is None:
        row = model(facility=facility, created_by=user)
    else:
        row = model.objects.select_for_update().filter(pk=pk, facility=facility).first()
        if row is None:
            raise OtError(f"This {label} was not found.")
    if fields.get("is_active") is False and pk is not None:
        if kind == "theatre" and row.operations.exclude(status__in=(*Operation.CLOSED, S.POSTPONED, S.RECOVERY)).exists():
            raise OtConflict("Operations are booked in this theatre. Move them first.")
        if kind == "checklist_line":
            # Every stage keeps a line: a stage with nothing to confirm would be a skipped stage.
            lines = list(ChecklistLine.objects.select_for_update().filter(
                facility=facility, stage=row.stage, is_active=True).order_by("pk"))
            if lines == [row]:
                raise OtConflict("This is the last line of this stage. Add another one first.")
    for name, value in fields.items():
        setattr(row, name, value.strip() if isinstance(value, str) else value)
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError:
        raise OtConflict(f"This {label} is empty or its code already exists.") from None
    audit(request, user, facility, f"ot.{kind}.saved", kind, row.pk, fields=sorted(fields))
    return row


# ---------------------------------------------------------------- booking

def _doctor(facility, doctor, what):
    if doctor is None or practitioner_for_user(doctor.staff.user, facility) != doctor:
        raise OtError(f"Choose {what} with a current registration at this facility.")
    return doctor


def _check_slot(operation, *, now):
    """The time makes sense, and theatre, team and patient are free. The caller holds every theatre."""
    starts, ends = operation.starts_at, operation.ends_at
    if starts is None or ends is None:
        raise OtError("Enter when the operation starts and ends.")
    if ends <= starts or ends - starts > LONGEST:
        raise OtError("The operation must end after it starts, within 24 hours.")
    if starts < now - CLOCK_TOLERANCE:
        raise OtError("The operation cannot start in the past.")
    team = {operation.surgeon_id: "surgeon", operation.anaesthetist_id: "anaesthetist"}
    for other in Operation.objects.filter(
            facility=operation.facility, status__in=(S.BOOKED, *Operation.IN_THEATRE), starts_at__lt=ends, ends_at__gt=starts,
    ).exclude(pk=operation.pk).order_by("starts_at"):
        busy = [f"the {team[pk]}" for pk in (other.surgeon_id, other.anaesthetist_id) if pk is not None and pk in team]
        if other.theatre_id == operation.theatre_id:
            busy.insert(0, "the theatre")
        if other.patient_id == operation.patient_id:
            busy.append("the patient")
        if busy:
            start, end = (f"{timezone.localtime(value):%Y-%m-%d %H:%M}" for value in (other.starts_at, other.ends_at))
            raise OtConflict(f"At that time {' and '.join(busy)} already has {other.number}, {start} to {end}.")


def _check_team(operation):
    if operation.anaesthetist_id == operation.surgeon_id:
        raise OtError("The surgeon and the anaesthetist are two different doctors.")
    if operation.anaesthetist_id is None and operation.anaesthesia != Operation.Anaesthesia.LOCAL:
        raise OtError("Choose the anaesthetist. Only local anaesthesia by the surgeon goes without one.")


def _keep_booking(operation, user, reason=""):
    BookingChange.objects.create(
        facility=operation.facility, operation=operation, theatre=operation.theatre, surgeon=operation.surgeon,
        anaesthetist=operation.anaesthetist, starts_at=operation.starts_at, ends_at=operation.ends_at,
        anaesthesia=operation.anaesthesia, reason=reason, created_by=user)


def _theatre(theatres, theatre_id):
    theatre = theatres.get(theatre_id)
    if theatre is None or not theatre.is_active:
        raise OtError("Choose a theatre in use at this facility.")
    return theatre


@transaction.atomic
def book(*, facility, patient, department, procedure_id, side, urgency, anaesthesia, theatre_id, surgeon, anaesthetist,
         starts_at, ends_at, user, details="", request=None, now=None):
    """Book an operation. Payment is never checked. An emergency follows the same rules for
    overlap: postpone the other operation to make room."""
    hold_module(facility, MODULE)
    missing = missing_setup(facility)
    if missing:
        raise OtError(f"The theatre setup is not complete: {'; '.join(missing)}.")
    patient = _lock_patient(facility, patient)
    if department is None or department.facility_id != facility.pk or not department.is_active:
        raise OtError("Choose an active department of this facility.")
    procedure = Procedure.objects.filter(pk=procedure_id, facility=facility, is_active=True).first()
    if procedure is None:
        raise OtError("Choose a procedure from this hospital's list.")
    now = now or timezone.now()
    theatres = lock_theatres(facility)
    operation = Operation(
        facility=facility, patient=patient, department=department, procedure=procedure, side=side, urgency=urgency,
        details=details.strip(), anaesthesia=anaesthesia, theatre=_theatre(theatres, theatre_id),
        surgeon=_doctor(facility, surgeon, "a surgeon"),
        anaesthetist=_doctor(facility, anaesthetist, "an anaesthetist") if anaesthetist else None,
        starts_at=starts_at, ends_at=ends_at, charge_rule=charge_rule(facility), created_by=user)
    _check_team(operation)
    _check_slot(operation, now=now)
    year = bs_year(now)
    operation.number = f"OT-{year}-{next_number(scope=facility.code, series_type=f'OT-{year}'):07d}"
    operation.save()
    _keep_booking(operation, user)
    audit(request, user, facility, "ot.operation.booked", "operation", operation.pk, number=operation.number, urgency=urgency)
    return operation


@transaction.atomic
def change_booking(*, facility, operation_id, reason, user, request=None, now=None, **changes):
    """Move the operation or change its team. Without a time it is postponed and keeps no slot.
    The pre-op checklist is done again afterwards; consent stays."""
    operation = lock_operation(facility, operation_id, *Operation.WAITING, action="change the booking")
    reason = required(reason, "Give the reason for the change.")
    theatres = lock_theatres(facility)
    if "theatre_id" in changes:
        operation.theatre = _theatre(theatres, changes["theatre_id"])
    if "surgeon" in changes:
        operation.surgeon = _doctor(facility, changes["surgeon"], "a surgeon")
    if "anaesthetist" in changes:
        operation.anaesthetist = _doctor(facility, changes["anaesthetist"], "an anaesthetist") \
            if changes["anaesthetist"] else None
    operation.anaesthesia = changes.get("anaesthesia", operation.anaesthesia)
    operation.starts_at, operation.ends_at = changes.get("starts_at"), changes.get("ends_at")
    _check_team(operation)
    postponed = operation.starts_at is None and operation.ends_at is None
    if not postponed:
        _theatre(theatres, operation.theatre_id)
        for doctor in filter(None, (operation.surgeon, operation.anaesthetist)):
            _doctor(facility, doctor, "doctors")
        _check_slot(operation, now=now or timezone.now())
    operation.status = S.POSTPONED if postponed else S.BOOKED
    operation.booking_version += 1
    operation.save()
    _keep_booking(operation, user, reason)
    audit(request, user, facility, "ot.operation.postponed" if postponed else "ot.operation.rebooked", "operation",
          operation.pk, booking_version=operation.booking_version)
    return operation


@transaction.atomic
def cancel(*, facility, operation_id, reason, user, request=None, now=None):
    """Possible until time-out. Nothing is charged for a cancelled operation."""
    operation = lock_operation(facility, operation_id, *Operation.WAITING, S.SIGNED_IN, action="cancel")
    operation.cancel_reason = required(reason, "Give the reason for cancelling.")
    entered = operation.status == S.SIGNED_IN
    operation.status, operation.closed_at = S.CANCELLED, now or timezone.now()
    operation.save()
    audit(request, user, facility, "ot.operation.cancelled", "operation", operation.pk, in_theatre=entered)
    return operation


@transaction.atomic
def take_over(*, facility, operation_id, theatre_role, reason, user, request=None):
    """The signed-in doctor becomes the surgeon or the anaesthetist, once the patient is in the
    theatre or later (for example to finish the note of a surgeon who left)."""
    doctor = own_practitioner(user, facility)
    operation = lock_operation(facility, operation_id, *Operation.IN_THEATRE, S.RECOVERY, S.COMPLETED, action="take over")
    reason = required(reason, "Give the reason for taking over.")
    if theatre_role == "surgeon" and OperationNote.objects.filter(operation=operation, signed_at__isnull=False).exists():
        raise OtConflict("The operation note is already signed.")
    if getattr(operation, f"{theatre_role}_id") == doctor.pk:
        return operation
    setattr(operation, theatre_role, doctor)
    _check_team(operation)
    operation.save()
    _keep_booking(operation, user, reason)
    audit(request, user, facility, "ot.operation.taken_over", "operation", operation.pk, theatre_role=theatre_role,
          practitioner_id=doctor.pk)
    return operation


# ---------------------------------------------------------------- consent and checklists

@transaction.atomic
def record_consent(*, facility, operation_id, kind, user, doctor=None, given_by="", relation="", witness="",
                   covers_anaesthesia=False, note="", request=None):
    """Consent, a refusal, or a doctor's decision to go ahead without it in an emergency."""
    Kind = OperationConsent.Kind
    operation = lock_operation(facility, operation_id, *Operation.WAITING, S.SIGNED_IN, action="record consent")
    given_by, relation, note = given_by.strip(), relation.strip(), note.strip()
    if kind == Kind.EMERGENCY:
        if operation.urgency != Operation.Urgency.EMERGENCY:
            raise OtError("Only an emergency operation can go ahead without consent.")
        doctor = own_practitioner(user, facility)
        required(note, "Write why consent could not be taken.")
        given_by, relation, covers_anaesthesia = "", "", False
    else:
        doctor = _doctor(facility, doctor, "the doctor who explained the operation,")
        if kind == Kind.GIVEN:
            required(given_by, "Enter who gave consent.")
            required(relation, "Enter their relation to the patient, or 'self'.")
        else:
            required(note, "Write why consent was refused or withdrawn.")
            covers_anaesthesia = False
    row = OperationConsent.objects.create(
        facility=facility, operation=operation, kind=kind, given_by=given_by, relation=relation, witness=witness.strip(),
        explained_by=doctor, covers_anaesthesia=covers_anaesthesia, note=note, created_by=user)
    audit(request, user, facility, "ot.consent.recorded", "operation", operation.pk, kind=kind)
    return row


STEPS = {  # stage: (status it needs, status it leads to)
    Stage.PRE_OP: (S.BOOKED, S.BOOKED), Stage.SIGN_IN: (S.BOOKED, S.SIGNED_IN),
    Stage.TIME_OUT: (S.SIGNED_IN, S.OPERATING), Stage.SIGN_OUT: (S.OPERATING, S.SIGNED_OUT),
}


def _answers(operation, stage, answers, user):
    """Exactly one answer for each line in use. A required line is not answered no, except in the
    pre-op checklist of an emergency, where a doctor takes responsibility in writing."""
    lines = {row.pk: row for row in ChecklistLine.objects.filter(facility=operation.facility, stage=stage, is_active=True)}
    given = {row["line_id"]: row for row in answers}
    if not lines:
        raise OtError("This stage has no checklist lines. An administrator adds them in Setup.")
    if len(given) != len(answers) or set(given) != set(lines):
        raise OtConflict("Answer every line of this checklist once. If the list has changed, reload it.")
    rows = []
    for pk, line in lines.items():
        answer, note = given[pk]["answer"], given[pk].get("note", "").strip()
        if answer != ChecklistAnswer.Answer.YES and not note:
            raise OtError(f"Write a note for the line that is not a yes: {line.label}")
        if answer == ChecklistAnswer.Answer.NO and line.is_required:
            if stage != Stage.PRE_OP or operation.urgency != Operation.Urgency.EMERGENCY:
                raise OtConflict(f"This line must be done before going on: {line.label}")
            if practitioner_for_user(user, operation.facility) is None:
                raise OtError("Only a doctor can send an emergency patient with a required line not done.")
        rows.append(ChecklistAnswer(
            facility=operation.facility, line=line, label=line.label, is_required=line.is_required, answer=answer, note=note,
            created_by=user))
    return rows


def _may_sign_in(operation, now):
    if is_deceased(operation.patient):  # died after the operation was booked
        raise OtConflict("This patient is recorded as deceased. Cancel the operation.")
    if pre_op_record(operation) is None:
        raise OtConflict("Complete the pre-op checklist for this booking first.")
    if abs(now - operation.starts_at) > SIGN_IN_WINDOW:
        raise OtConflict("This operation is booked for another time. Change the booking first.")
    # Taken by the theatre lock; the database has the same rule.
    if Operation.objects.filter(theatre=operation.theatre, status__in=Operation.IN_THEATRE).exists():
        raise OtConflict(f"{operation.theatre.name} still has another patient in it.")
    if Operation.objects.filter(patient=operation.patient, status__in=(*Operation.IN_THEATRE, S.RECOVERY)).exists():
        raise OtConflict("This patient is still in the theatre department for another operation.")


@transaction.atomic
def confirm_stage(*, facility, operation_id, stage, answers, user, at=None, note="", request=None, now=None):
    """Confirm one checklist. Sign-in puts the patient in the theatre, time-out starts the
    operation, sign-out ends it. No stage can be skipped or repeated, also not in an emergency."""
    needs, leads_to = STEPS[stage]
    operation = lock_operation(facility, operation_id, needs, action=f"confirm {Stage(stage).label.split(',')[0].lower()}")
    if stage == Stage.PRE_OP and pre_op_record(operation) is not None:
        raise OtConflict("The pre-op checklist of this booking is already confirmed.")
    now = now or timezone.now()
    rows = _answers(operation, stage, answers, user)
    if stage in (Stage.SIGN_IN, Stage.TIME_OUT):
        problem = consent_problem(operation)
        if problem:
            raise OtConflict(problem)
    if stage == Stage.SIGN_IN:
        lock_theatres(facility)
        _may_sign_in(operation, now)
    previous = operation.checklists.filter(booking_version=operation.booking_version).last()
    at = moment(at, now=now, earliest=previous.at if previous and stage != Stage.PRE_OP else operation.created_at,
                what="The time", after="the previous step")
    if stage == Stage.SIGN_IN:
        operation.entered_at, operation.admission = at, open_admission(operation.patient)
    record = ChecklistRecord.objects.create(
        facility=facility, operation=operation, stage=stage, booking_version=operation.booking_version, at=at,
        note=note.strip(), created_by=user)
    for row in rows:
        row.record = record
        row.save()
    operation.status = leads_to
    operation.save()
    audit(request, user, facility, "ot.checklist.confirmed", "operation", operation.pk, stage=stage,
          not_done=sum(row.answer == "no" for row in rows))
    return operation


# ---------------------------------------------------------------- leaving the theatre

def theatre_blocks(operation):
    """Started blocks of the hospital's length, at least one."""
    minutes = (operation.left_at - operation.entered_at).total_seconds() / 60
    return max(1, math.ceil(minutes / operation.charge_rule.block_minutes))


@transaction.atomic
def leave_theatre(*, facility, operation_id, user, at=None, request=None, now=None):
    """The patient goes to recovery and the theatre is free. Procedure and theatre time are
    recorded as unpriced charges."""
    operation = lock_operation(facility, operation_id, S.SIGNED_OUT, action="leave the theatre")
    signed_out = operation.checklists.get(stage=Stage.SIGN_OUT)
    operation.left_at = moment(at, now=now or timezone.now(), earliest=signed_out.at, what="The time", after="sign-out")
    operation.status = S.RECOVERY
    operation.save()
    event = {"facility": facility, "patient": operation.patient, "source_module": MODULE, "source_type": "operation",
             "source_id": operation.pk, "occurred_at": operation.left_at}
    capture_charge(charge_key="procedure", service_code=f"OT-PROC-{operation.procedure.code}",
                   description=f"Operation: {operation.procedure.name}", **event)
    capture_charge(charge_key="time", service_code=f"OT-TIME-{operation.theatre.code}", quantity=theatre_blocks(operation),
                   description=f"{operation.theatre.name}, blocks of {operation.charge_rule.block_minutes} minutes", **event)
    audit(request, user, facility, "ot.operation.left_theatre", "operation", operation.pk)
    return operation


@transaction.atomic
def return_patient(*, facility, operation_id, destination, condition, user, handed_to="", at=None, request=None, now=None):
    """The patient leaves the theatre department. A move to another bed is made in Inpatients,
    and a death is also recorded there or in Emergency by the treating doctor."""
    To = OperationReturn.Destination
    operation = lock_operation(facility, operation_id, S.RECOVERY, action="hand the patient over")
    admission = open_admission(operation.patient)
    in_emergency = has_open_visit(operation.patient)
    if destination in (To.WARD, To.ICU) and admission is None:
        raise OtError("The patient is not admitted. Admit them first, or choose where they really go.")
    if destination == To.EMERGENCY and not in_emergency:
        raise OtError("The patient has no open emergency visit.")
    if destination == To.HOME and (admission is not None or in_emergency):
        raise OtError("The patient is admitted or still in Emergency, and is sent home from there.")
    now = now or timezone.now()
    at = moment(at, now=now, earliest=operation.left_at, what="The time", after="leaving the theatre")
    condition = required(condition, "Write the patient's condition and what the next team must know.")
    handed_to = handed_to.strip() if destination == To.DIED else required(handed_to, "Enter who received the patient.")
    OperationReturn.objects.create(
        facility=facility, operation=operation, destination=destination, at=at, condition=condition, handed_to=handed_to,
        created_by=user)
    operation.status, operation.closed_at = S.COMPLETED, now
    operation.admission = operation.admission or admission
    operation.save()
    audit(request, user, facility, "ot.operation.completed", "operation", operation.pk, destination=destination)
    return operation


# ---------------------------------------------------------------- anaesthesia and recovery records

ENTRY_STATUSES = {TheatreEntry.Record.ANAESTHESIA: (*Operation.IN_THEATRE, S.RECOVERY), TheatreEntry.Record.RECOVERY: (S.RECOVERY,)}


@transaction.atomic
def add_entry(*, facility, operation_id, record, kind, user, at=None, corrects_id=None, text="", dose="", request=None,
              now=None, **readings):
    """One timed line. A doctor keeps the anaesthesia record; theatre staff keep recovery. A
    correction replaces a line and is accepted also after the patient has left."""
    anaesthesia = record == TheatreEntry.Record.ANAESTHESIA
    if anaesthesia:
        own_practitioner(user, facility)
    assessment = kind == TheatreEntry.Kind.ASSESSMENT
    if assessment and not anaesthesia:
        raise OtError("The assessment before anaesthesia belongs to the anaesthesia record.")
    statuses = () if corrects_id else Operation.WAITING if assessment else ENTRY_STATUSES[record]
    operation = lock_operation(facility, operation_id, *statuses, action="add this to the record")
    corrects = correctable(operation.entries.filter(record=record), corrects_id)
    if corrects is not None and assessment != (corrects.kind == TheatreEntry.Kind.ASSESSMENT):
        raise OtError("An assessment is corrected by an assessment, and other lines by other lines.")
    text, dose = text.strip(), dose.strip()
    readings = {name: value for name, value in readings.items() if value is not None}
    if kind == TheatreEntry.Kind.READINGS:
        if not readings:
            raise OtError("Enter at least one reading.")
    else:
        required(text, "Write what was given or what happened.")
        if readings:
            raise OtError("Enter readings as a line of their own.")
    if kind in (TheatreEntry.Kind.DRUG, TheatreEntry.Kind.FLUID):
        required(dose, "Enter the dose and route, or the volume.")
    elif dose:
        raise OtError("A dose belongs to a medicine or a fluid.")
    pressure = readings.get("bp_systolic"), readings.get("bp_diastolic")
    if (pressure[0] is None) != (pressure[1] is None):
        raise OtError("Blood pressure needs both numbers.")
    if pressure[0] is not None and pressure[1] > pressure[0]:
        raise OtError("The lower blood pressure number cannot be above the upper one.")
    if corrects is not None and not text:
        raise OtError("Write what was wrong with the earlier line.")
    earliest = operation.created_at if assessment else operation.entered_at if anaesthesia else operation.left_at
    row = TheatreEntry.objects.create(
        facility=facility, operation=operation, record=record, kind=kind, text=text, dose=dose, corrects=corrects,
        at=moment(at or (corrects.at if corrects else None), now=now or timezone.now(), earliest=earliest, what="The time",
                  after="the booking" if assessment else "entering the theatre" if anaesthesia else "leaving the theatre"),
        created_by=user, **readings)
    audit(request, user, facility, f"ot.{record}.recorded", "operation", operation.pk, kind=kind, correction=corrects is not None)
    return row


# ---------------------------------------------------------------- implants

def implant_stock_hook(*, implant, corrects=None):
    """WHERE STORES CONNECTS. Called once for every implant recorded or corrected, in the same
    transaction. Stores will issue `implant.batch` from the theatre store here, and put back what
    `corrects` had taken. Until then no stock moves."""


def _charge_implant(implant, corrects, user, request):
    """One unpriced charge per implant. When the earlier charge is already billed the record is
    still corrected, and the bill is left for a credit note. Returns whether that happened."""
    facility = implant.facility
    if corrects is not None:
        old = PendingCharge.objects.filter(
            facility=facility, source_module=MODULE, source_type="implant", source_id=str(corrects.pk)).first()
        if old is not None and old.status == PendingCharge.Status.PENDING:
            try:
                cancel_charge(facility=facility, charge_id=old.pk, reason="Implant record corrected", actor=user, request=request)
            except ValidationError:  # billed or cancelled a moment ago
                old.refresh_from_db()
        if old is not None and old.status == PendingCharge.Status.BILLED:
            return True
    if implant.quantity:
        code = f"OT-IMPLANT-{implant.batch.item.sku}" if implant.batch else "OT-IMPLANT"
        capture_charge(
            facility=facility, patient=implant.operation.patient, source_module=MODULE, source_type="implant", source_id=implant.pk,
            service_code=code if len(code) <= 40 else "OT-IMPLANT", description=f"Implant: {implant.name}",
            quantity=implant.quantity, occurred_at=implant.created_at)
    return False


@transaction.atomic
def record_implant(*, facility, operation_id, body_site, user, batch_id=None, name="", manufacturer="", batch_no="", serial_no="",
                   expiry_date=None, quantity=1, note="", corrects_id=None, request=None):
    """What was left in the patient, traceable by batch or serial number. When a stock batch is
    chosen its name, numbers and expiry are copied from stores."""
    operation = lock_operation(
        facility, operation_id, S.OPERATING, S.SIGNED_OUT, S.RECOVERY, S.COMPLETED, action="record an implant")
    corrects = correctable(operation.implants.all(), corrects_id)
    note, batch = note.strip(), None
    if corrects is not None:
        required(note, "Write what was wrong with the earlier record.")
    elif not quantity:
        raise OtError("Enter how many were implanted.")
    values = {"name": name.strip(), "manufacturer": manufacturer.strip(), "batch_no": batch_no.strip(),
              "serial_no": serial_no.strip(), "expiry_date": expiry_date}
    if batch_id is not None:
        batch = StockBatch.objects.select_related("item").filter(
            pk=batch_id, facility=facility, item__category="implant").first() if is_module_enabled(facility, "stores") else None
        if batch is None:
            raise OtError("Choose an implant batch from this hospital's stores.")
        values.update(name=batch.item.name, batch_no=batch.batch_no, serial_no=batch.serial_no or values["serial_no"],
                      expiry_date=batch.expiry_date or expiry_date)
    required(values["name"], "Enter the implant.")
    if not values["batch_no"] and not values["serial_no"]:
        raise OtError("Enter the batch or serial number, so the implant can be found in a recall.")
    if values["serial_no"] and quantity > 1:
        raise OtError("A serial number belongs to one implant. Record each one separately.")
    if quantity and values["expiry_date"] and values["expiry_date"] < timezone.localdate(operation.entered_at):
        raise OtError("This implant had expired on the day of the operation. Correct the date if it was typed wrongly.")
    if quantity and values["serial_no"]:
        lock_theatres(facility)  # the same serial is not recorded twice at the same moment
        used = Implant.objects.filter(
            facility=facility, name__iexact=values["name"], serial_no__iexact=values["serial_no"], correction__isnull=True,
            quantity__gt=0).exclude(pk=corrects_id).first()
        if used is not None:
            raise OtConflict("This serial number is already recorded for an implant. Check the label.")
    row = Implant.objects.create(
        facility=facility, operation=operation, batch=batch, body_site=required(body_site, "Enter where it was implanted."),
        quantity=quantity, note=note, corrects=corrects, created_by=user, **values)
    implant_stock_hook(implant=row, corrects=corrects)
    billed = _charge_implant(row, corrects, user, request)
    audit(request, user, facility, "ot.implant.recorded", "operation", operation.pk, correction=corrects is not None,
          earlier_charge_already_billed=billed)
    return row


# ---------------------------------------------------------------- operation note

def _own_note(facility, operation_id, user, *statuses):
    doctor = own_practitioner(user, facility)
    operation = lock_operation(facility, operation_id, *statuses, action="write the operation note")
    if doctor.pk != operation.surgeon_id:
        raise OtError("Only the surgeon of this operation writes its note.")
    return doctor, operation, OperationNote.objects.select_for_update().filter(operation=operation).first()


def _unsigned(note, expected_version):
    if note is not None and note.signed_at:
        raise OtConflict("This note is signed. Add an addendum instead.")
    if expected_version != (note.version if note else 0):
        raise OtConflict("Someone else saved this note. Reload it first.")


@transaction.atomic
def save_note(*, facility, operation_id, expected_version, fields, user, request=None):
    _, operation, note = _own_note(facility, operation_id, user, S.OPERATING, S.SIGNED_OUT, S.RECOVERY, S.COMPLETED)
    _unsigned(note, expected_version)
    note = note or OperationNote(facility=facility, operation=operation, created_by=user)
    note.version += 1
    note.save()
    OperationNoteVersion.objects.create(
        facility=facility, note=note, version=note.version, created_by=user,
        **{name: (fields.get(name) or "").strip() for name in NOTE_FIELDS})
    audit(request, user, facility, "ot.note.saved", "operation", operation.pk, version=note.version)
    return note


@transaction.atomic
def sign_note(*, facility, operation_id, expected_version, user, request=None, now=None):
    doctor, operation, note = _own_note(facility, operation_id, user, S.SIGNED_OUT, S.RECOVERY, S.COMPLETED)
    if note is None:
        raise OtError("Save the note before signing it.")
    _unsigned(note, expected_version)
    content = note.versions.first()
    if not content.performed or not content.findings:
        raise OtError("Write the operation performed and the findings before signing.")
    note.signed_at, note.signed_by = now or timezone.now(), doctor
    note.save(update_fields=["signed_at", "signed_by"])
    audit(request, user, facility, "ot.note.signed", "operation", operation.pk, version=note.version)
    return note


@transaction.atomic
def add_note_addendum(*, facility, operation_id, text, user, request=None):
    _, operation, note = _own_note(facility, operation_id, user)
    if note is None or not note.signed_at:
        raise OtConflict("Addenda are for a signed note. Edit the draft instead.")
    OperationNoteAddendum.objects.create(
        facility=facility, note=note, text=required(text, "Write the addendum."), created_by=user)
    audit(request, user, facility, "ot.note.addendum_added", "operation", operation.pk)
    return note
