"""Emergency rules. Views only translate HTTP.

Lock order everywhere: patient, visit, encounter, bed (patient merge takes patient, then visit).
"""
import math

from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.charges.models import PendingCharge
from apps.charges.services import cancel_charge, capture_charge
from apps.core.audit import record_security_event
from apps.core.models import Facility, FacilityModule
from apps.core.modules import is_module_enabled
from apps.core.services import next_number
from apps.emr import services as emr
from apps.emr.bsdate import bs_year
from apps.emr.models import Encounter
from apps.identity.selectors import practitioner_for_user
from apps.patients.models import Patient
from apps.patients.services import is_deceased, register_patient, register_unknown_patient

from .models import (
    LEVELS, AdmissionRequest, BedStay, Disposition, DoctorAssignment, EmergencyBed, EmergencySettings,
    EmergencyVisit, MedicoLegalAddendum, MedicoLegalCase, MedicoLegalVersion, TriageAssessment,
)
from .selectors import settings_for

MODULE = "emergency"


class EmergencyError(Exception):
    """An emergency rule said no."""


class EmergencyConflict(EmergencyError):
    """Someone else got there first, or the record has moved on."""


def _audit(request, user, facility, action, resource_type, resource_id, **metadata):
    record_security_event(
        request=request, actor=user, facility=facility, action=f"emergency.{action}", result="success",
        resource_type=resource_type, resource_id=resource_id, metadata=metadata)


def _lock_visit(facility, visit_id, *, must_be_open=True):
    patient_id = EmergencyVisit.objects.filter(pk=visit_id, facility=facility).values_list("patient_id", flat=True).first()
    if patient_id is None:
        raise EmergencyError("Emergency visit not found.")
    patient = Patient.objects.select_for_update().get(pk=patient_id)
    visit = EmergencyVisit.objects.select_for_update(of=("self",)).select_related("encounter").get(pk=visit_id)
    visit.patient = patient
    if must_be_open and visit.status != EmergencyVisit.Status.OPEN:
        raise EmergencyConflict(f"Visit {visit.encounter.number} is already {visit.status}.")
    return visit


def _doctor(user, facility):
    practitioner = practitioner_for_user(user, facility)
    if practitioner is None:
        raise EmergencyError("Only a doctor with a current practitioner registration here can do this.")
    return practitioner


# ---------------------------------------------------------------- setup

@transaction.atomic
def save_settings(*, facility, department, targets, user, request=None):
    if department.facility_id != facility.pk or not department.is_active:
        raise EmergencyError("Choose an active department of this facility.")
    row, _ = EmergencySettings.objects.update_or_create(
        facility=facility, defaults={"tenant_id": facility.tenant_id, "department": department, **targets})
    _audit(request, user, facility, "settings.updated", "emergency_settings", row.pk, targets=targets,
           department=department.code)
    return row


@transaction.atomic
def save_bed(*, facility, user, bed_id=None, request=None, **fields):
    """Add a bed, rename it, or take it out of use (never while a patient is on it)."""
    if bed_id is None:
        bed = EmergencyBed(facility=facility)
    else:
        bed = EmergencyBed.objects.select_for_update().filter(pk=bed_id, facility=facility).first()
        if bed is None:
            raise EmergencyError("Bed not found.")
        if fields.get("is_active") is False and bed.stays.filter(ended_at__isnull=True).exists():
            raise EmergencyConflict("Move the patient off this bed before taking it out of use.")
    for name, value in fields.items():
        setattr(bed, name, value)
    try:
        with transaction.atomic():
            bed.save()
    except IntegrityError:
        raise EmergencyConflict(f"A bed with code {bed.code} already exists.") from None
    _audit(request, user, facility, "bed.saved", "emergency_bed", bed.pk, code=bed.code, is_active=bed.is_active)
    return bed


# ---------------------------------------------------------------- arrival

@transaction.atomic
def register_visit(*, facility, patient, complaint, user, arrival_mode=EmergencyVisit.ArrivalMode.WALK_IN,
                   brought_by="", identifying_marks="", request=None, now=None):
    """Open the visit, its ER encounter and number, and the registration charge together.
    Payment is never checked."""
    from apps.scheduling.services import _share_lock
    # Before the number series: creating a patient locks the facility first, then the series.
    _share_lock(Facility, facility.pk)
    for pk in FacilityModule.objects.filter(facility=facility, module_id=MODULE).values_list("pk", flat=True):
        _share_lock(FacilityModule, pk)
    if not is_module_enabled(facility, MODULE):
        raise EmergencyError("The emergency module is switched off.")
    settings = settings_for(facility)
    if settings is None or not settings.department.is_active:
        raise EmergencyError("Choose the emergency department in Emergency setup before registering patients.")
    complaint = complaint.strip()
    if not complaint:
        raise EmergencyError("Enter why the patient came.")
    patient = Patient.objects.select_for_update().get(pk=patient.pk)
    if patient.registered_facility_id != facility.pk or patient.status == Patient.Status.MERGED:
        raise EmergencyError("Patient not found at this facility.")
    if is_deceased(patient):
        raise EmergencyError(
            "This patient is recorded as deceased. If this is a different person, register them as unknown.")
    if EmergencyVisit.objects.filter(patient=patient, status=EmergencyVisit.Status.OPEN).exists():
        raise EmergencyConflict("This patient already has an open emergency visit.")
    now = now or timezone.now()
    encounter = emr.open_direct_encounter(
        facility=facility, department=settings.department, patient=patient, encounter_type=Encounter.Type.ER, now=now)
    visit = EmergencyVisit.objects.create(
        facility=facility, encounter=encounter, patient=patient, complaint=complaint, arrival_mode=arrival_mode,
        brought_by=brought_by.strip(), identifying_marks=identifying_marks.strip(), arrived_at=now, created_by=user)
    capture_charge(
        facility=facility, patient=patient, source_module=MODULE, source_type="er_visit", source_id=visit.pk,
        charge_key="registration", service_code="ER-REGISTRATION", description="Emergency registration",
        occurred_at=now)
    _audit(request, user, facility, "visit.registered", "emergency_visit", visit.pk, number=encounter.number,
           unknown=patient.status == Patient.Status.UNKNOWN)
    return visit


@transaction.atomic
def register_arrival(*, facility, user, patient=None, new_patient=None, unknown=None, request=None, now=None, **visit):
    """Register someone who is already on file, a new named patient, or an unknown one."""
    if patient is None:
        if new_patient is not None:
            patient = register_patient(facility=facility, data=new_patient, registered_by=user)
        else:
            patient = register_unknown_patient(facility=facility, **unknown)
        record_security_event(
            request=request, actor=user, facility=facility, action="patient.registered", result="success",
            resource_type="patient", resource_id=patient.pk, metadata={"source": MODULE, "unknown": unknown is not None})
    return register_visit(facility=facility, patient=patient, user=user, request=request, now=now, **visit)


@transaction.atomic
def cancel_visit(*, facility, visit_id, reason, user, request=None, now=None):
    """Undo a visit registered by mistake, before any care is recorded. The number stays used
    and the patient record stays; only the visit and its registration charge are cancelled."""
    visit = _lock_visit(facility, visit_id)
    reason = reason.strip()
    if not reason:
        raise EmergencyError("Give a reason for cancelling.")
    # One message for every kind of record, so it never reveals a medico-legal case.
    if (visit.encounter.practitioner_id or visit.triage_history.exists() or visit.bed_stays.exists()
            or visit.doctor_history.exists() or _case(visit) is not None):
        raise EmergencyConflict(emr.RECORDED)
    now = now or timezone.now()
    try:
        visit.encounter = emr.cancel_direct_encounter(visit.encounter_id, reason=reason, now=now)
    except emr.CareRecorded as problem:
        raise EmergencyConflict(str(problem)) from problem
    visit.status, visit.closed_at, visit.cancel_reason = EmergencyVisit.Status.CANCELLED, now, reason[:200]
    visit.save(update_fields=["status", "closed_at", "cancel_reason"])
    for charge in PendingCharge.objects.filter(
            facility=facility, source_module=MODULE, source_type="er_visit", source_id=str(visit.pk)).exclude(status="cancelled"):
        cancel_charge(facility=facility, charge_id=charge.pk, reason=f"Visit cancelled: {reason}"[:250], actor=user, request=request)
    _audit(request, user, facility, "visit.cancelled", "emergency_visit", visit.pk)
    return visit


# ---------------------------------------------------------------- care

@transaction.atomic
def triage(*, facility, visit_id, level, user, note="", request=None, now=None):
    """Record the level the nurse or doctor chose. The system never suggests one."""
    visit = _lock_visit(facility, visit_id)
    if level not in LEVELS:
        raise EmergencyError("The triage level must be 1 to 5.")
    note = note.strip()
    if visit.current_level is not None and not note:
        raise EmergencyError("Give the reason for triaging again.")
    row = TriageAssessment.objects.create(
        facility=facility, visit=visit, level=level, note=note, assessed_at=now or timezone.now(), created_by=user)
    previous, visit.current_level = visit.current_level, level
    visit.save(update_fields=["current_level"])
    _audit(request, user, facility, "visit.triaged", "emergency_visit", visit.pk, level=level, previous=previous)
    return row


@transaction.atomic
def record_vitals(*, facility, visit_id, values, user, request=None):
    """Vitals live in the EMR; this only opens them to ER nurses, who hold no EMR write access."""
    visit = _lock_visit(facility, visit_id)
    values = dict(values)
    vitals = emr.record_vitals(
        visit.encounter_id, recorded_by=user, taken_at=values.pop("taken_at", None), note=values.pop("note", ""),
        corrects_id=values.pop("corrects", None), values=values)
    _audit(request, user, facility, "vitals.recorded", "vitals", vitals.pk, visit_id=str(visit.pk))
    return vitals


@transaction.atomic
def take_patient(*, facility, visit_id, user, reason="", request=None, now=None):
    """The signed-in doctor becomes the treating doctor. Taking over from a colleague needs a reason."""
    practitioner = _doctor(user, facility)
    visit = _lock_visit(facility, visit_id)
    previous, reason = visit.encounter.practitioner_id, reason.strip()
    if previous == practitioner.pk:
        return visit
    if previous is not None and not reason:
        raise EmergencyConflict("Another doctor is treating this patient. Give a reason to take over.")
    now = now or timezone.now()
    visit.encounter = emr.assign_practitioner(visit.encounter_id, practitioner=practitioner, now=now)
    DoctorAssignment.objects.create(
        facility=facility, visit=visit, practitioner=practitioner, reason=reason, assigned_at=now, created_by=user)
    _audit(request, user, facility, "visit.doctor_assigned", "emergency_visit", visit.pk,
           practitioner_id=practitioner.pk, previous_practitioner_id=previous)
    return visit


def _end_stay(visit, now):
    stay = BedStay.objects.select_for_update().filter(visit=visit, ended_at__isnull=True).first()
    if stay is not None:
        stay.ended_at = max(now, stay.started_at)
        stay.save(update_fields=["ended_at"])
    return stay


@transaction.atomic
def assign_bed(*, facility, visit_id, bed_id, user, request=None, now=None):
    """Put the patient on a free bed, leaving their previous one."""
    visit = _lock_visit(facility, visit_id)
    bed = EmergencyBed.objects.select_for_update().filter(pk=bed_id, facility=facility).first()
    if bed is None or not bed.is_active:
        raise EmergencyError("Choose a bed that is in use at this facility.")
    current = BedStay.objects.filter(bed=bed, ended_at__isnull=True).first()
    if current is not None:
        if current.visit_id == visit.pk:
            return current
        raise EmergencyConflict(f"Bed {bed.code} is occupied. Choose another bed.")
    now = now or timezone.now()
    _end_stay(visit, now)
    stay = BedStay.objects.create(facility=facility, visit=visit, bed=bed, started_at=now, created_by=user)
    _audit(request, user, facility, "bed.assigned", "emergency_visit", visit.pk, bed=bed.code)
    return stay


@transaction.atomic
def release_bed(*, facility, visit_id, user, request=None, now=None):
    visit = _lock_visit(facility, visit_id)
    if _end_stay(visit, now or timezone.now()) is None:
        raise EmergencyConflict("This patient is not on a bed.")
    _audit(request, user, facility, "bed.released", "emergency_visit", visit.pk)


# ---------------------------------------------------------------- leaving

def _required(data, field, message):
    value = (data.get(field) or "").strip()
    if not value:
        raise EmergencyError(message)
    return value


def _disposition_fields(kind, data, now):
    """The fields each way of leaving must have. Anything sent for another kind is refused."""
    Kind = Disposition.Kind
    allowed = {
        Kind.DISCHARGE: {"follow_up"}, Kind.ADMIT: {"department"}, Kind.REFER: {"referred_to"},
        Kind.LAMA: {"risks_explained", "signed_by_name", "signed_by_relation"}, Kind.DEATH: {"died_at", "brought_dead"},
    }[kind]
    extra = sorted(name for name, value in data.items() if value and name not in allowed | {"summary"})
    if extra:
        raise EmergencyError(f"These details do not belong to this outcome: {', '.join(extra)}.")
    fields = {"summary": _required(data, "summary", {
        Kind.DISCHARGE: "Write the discharge advice.",
        Kind.ADMIT: "Write why the patient needs admission.",
        Kind.REFER: "Write why the patient is referred.",
        Kind.LAMA: "Write why the patient is leaving.",
        Kind.DEATH: "Write the cause of death.",
    }[kind])}
    if kind == Kind.DISCHARGE:
        fields["follow_up"] = (data.get("follow_up") or "").strip()
    elif kind == Kind.REFER:
        fields["referred_to"] = _required(data, "referred_to", "Enter where the patient is referred to.")
    elif kind == Kind.LAMA:
        if not data.get("risks_explained"):
            raise EmergencyError("Confirm that the risks of leaving were explained.")
        fields.update(
            risks_explained=True,
            signed_by_name=_required(data, "signed_by_name", "Enter who signed the form."),
            signed_by_relation=_required(data, "signed_by_relation", "Enter the signer's relation to the patient."))
    elif kind == Kind.DEATH:
        if data.get("died_at") is None:
            raise EmergencyError("Enter the time of death.")
        if data["died_at"] > now:
            raise EmergencyError("The time of death cannot be in the future.")
        fields.update(died_at=data["died_at"], brought_dead=bool(data.get("brought_dead")))
    return fields


def _capture_observation(facility, visit, now):
    """One unpriced charge for all time spent on ER beds, in started hours."""
    stays = list(BedStay.objects.filter(visit=visit))
    if not stays:
        return
    seconds = sum((stay.ended_at - stay.started_at).total_seconds() for stay in stays)
    capture_charge(
        facility=facility, patient=visit.patient, source_module=MODULE, source_type="er_visit", source_id=visit.pk,
        charge_key="observation", service_code="ER-OBSERVATION", description="Emergency observation (hours)",
        quantity=max(1, math.ceil(seconds / 3600)), occurred_at=now)


@transaction.atomic
def close_visit(*, facility, visit_id, kind, data, user, request=None, now=None):
    """End the visit, once. Discharge, admission, referral and death are the treating
    doctor's decision; a patient may also leave against advice before any doctor saw them."""
    visit = _lock_visit(facility, visit_id)
    now = now or timezone.now()
    practitioner = practitioner_for_user(user, facility)
    treating = practitioner is not None and practitioner.pk == visit.encounter.practitioner_id
    if kind != Disposition.Kind.LAMA and not treating:
        raise EmergencyError("Only the treating doctor can record this. Take the patient first.")
    data = dict(data)
    department = data.get("department")
    fields = _disposition_fields(kind, data, now)
    if kind == Disposition.Kind.DEATH and fields["died_at"] < visit.arrived_at and not fields["brought_dead"]:
        raise EmergencyError("The time of death is before arrival. Mark the patient as brought dead if that is right.")
    if kind == Disposition.Kind.ADMIT and (
            department is None or department.facility_id != facility.pk or not department.is_active):
        raise EmergencyError("Choose the department to admit to.")

    _end_stay(visit, now)
    disposition = Disposition.objects.create(
        facility=facility, visit=visit, kind=kind, decided_at=now, created_by=user, **fields)
    visit.encounter = emr.close_direct_encounter(visit.encounter_id, now=now)
    visit.status, visit.closed_at = EmergencyVisit.Status.CLOSED, now
    visit.save(update_fields=["status", "closed_at"])
    if kind == Disposition.Kind.ADMIT:
        AdmissionRequest.objects.create(
            facility=facility, visit=visit, department=department, requested_by=practitioner,
            reason=fields["summary"], requested_at=now, created_by=user)
    if kind == Disposition.Kind.DEATH and visit.patient.status == Patient.Status.ACTIVE:
        # An unknown patient stays "unknown" so they can still be identified; the correction
        # service then marks them deceased (see died_in_emergency).
        visit.patient.status = Patient.Status.DECEASED
        visit.patient.save(update_fields=["status"])
    _capture_observation(facility, visit, now)
    _audit(request, user, facility, "visit.closed", "emergency_visit", visit.pk, outcome=kind)
    return disposition


@transaction.atomic
def accept_admission_request(*, facility, request_id, patient, user, request=None, now=None):
    """IPD calls this in the transaction that admits the patient, whose row it already locks."""
    row = AdmissionRequest.objects.select_for_update().filter(
        pk=request_id, facility=facility, visit__patient=patient).first()
    if row is None:
        raise EmergencyError("Admission request not found.")
    if row.status != AdmissionRequest.Status.PENDING:
        raise EmergencyConflict("This admission request is no longer pending.")
    row.status, row.accepted_at = AdmissionRequest.Status.ACCEPTED, now or timezone.now()
    row.save(update_fields=["status", "accepted_at"])
    _audit(request, user, facility, "admission_request.accepted", "admission_request", row.pk)
    return row


@transaction.atomic
def reopen_admission_request(*, facility, request_id, user, request=None):
    """The admission made from this request was a mistake: the patient is waiting again."""
    row = AdmissionRequest.objects.select_for_update().get(pk=request_id, facility=facility)
    row.status, row.accepted_at = AdmissionRequest.Status.PENDING, None
    row.save(update_fields=["status", "accepted_at"])
    _audit(request, user, facility, "admission_request.reopened", "admission_request", row.pk)
    return row


@transaction.atomic
def cancel_admission_request(*, facility, request_id, reason, user, request=None, now=None):
    _doctor(user, facility)
    visit_id = AdmissionRequest.objects.filter(pk=request_id, facility=facility).values_list("visit_id", flat=True).first()
    if visit_id is None:
        raise EmergencyError("Admission request not found.")
    _lock_visit(facility, visit_id, must_be_open=False)
    row = AdmissionRequest.objects.select_for_update().get(pk=request_id)
    if row.status != AdmissionRequest.Status.PENDING:
        raise EmergencyConflict("This admission request is no longer pending.")
    if not reason.strip():
        raise EmergencyError("Give a reason for cancelling.")
    row.status, row.cancelled_at, row.cancel_reason = AdmissionRequest.Status.CANCELLED, now or timezone.now(), reason.strip()
    row.save(update_fields=["status", "cancelled_at", "cancel_reason"])
    _audit(request, user, facility, "admission_request.cancelled", "admission_request", row.pk)
    return row


# ---------------------------------------------------------------- medico-legal cases
# Audit rows name the case, never the visit or patient: the audit list is read by staff
# who may not know that this patient has a medico-legal case.

def _case(visit, *, lock=False):
    cases = MedicoLegalCase.objects.filter(visit=visit)
    return (cases.select_for_update() if lock else cases).first()


def view_case(*, facility, visit, user, request=None):
    case = _case(visit)
    _audit(request, user, facility, "mlc.viewed", "medico_legal_case", case.pk if case else "", found=case is not None)
    return case


def _unlocked_case(visit, expected_version):
    case = _case(visit, lock=True)
    if case is not None and case.locked_at:
        raise EmergencyConflict("This record is locked. Add an addendum instead.")
    if expected_version != (case.version if case else 0):
        raise EmergencyConflict("Someone else saved this record. Reload it first.")
    return case


@transaction.atomic
def save_case(*, facility, visit_id, expected_version, fields, user, request=None, now=None):
    """Start the case, or save a new version of it. Allowed after the visit closes: the
    police often come later."""
    visit = _lock_visit(facility, visit_id, must_be_open=False)
    now = now or timezone.now()
    fields = {name: value.strip() if isinstance(value, str) else value for name, value in fields.items()}
    if not fields.get("description"):
        raise EmergencyError("Describe what happened.")
    for name in ("incident_at", "police_informed_at"):
        if fields.get(name) and fields[name] > now:
            raise EmergencyError("The incident and police times cannot be in the future.")
    if fields.get("police_informed_at") and not fields.get("police_station"):
        raise EmergencyError("Enter the police station that was informed.")
    case = _unlocked_case(visit, expected_version)
    if case is None:
        year = bs_year(now)
        case = MedicoLegalCase(
            facility=facility, visit=visit, created_by=user,
            number=f"MLC-{year}-{next_number(scope=facility.code, series_type=f'MLC-{year}'):07d}")
    case.version += 1
    case.save()
    MedicoLegalVersion.objects.create(facility=facility, case=case, version=case.version, created_by=user, **fields)
    _audit(request, user, facility, "mlc.saved", "medico_legal_case", case.pk, version=case.version)
    return case


@transaction.atomic
def lock_case(*, facility, visit_id, expected_version, user, request=None, now=None):
    visit = _lock_visit(facility, visit_id, must_be_open=False)
    case = _unlocked_case(visit, expected_version)
    if case is None:
        raise EmergencyError("There is no medico-legal record to lock.")
    case.locked_at, case.locked_by = now or timezone.now(), user
    case.save(update_fields=["locked_at", "locked_by"])
    _audit(request, user, facility, "mlc.locked", "medico_legal_case", case.pk, version=case.version)
    return case


@transaction.atomic
def add_case_addendum(*, facility, visit_id, text, user, request=None):
    visit = _lock_visit(facility, visit_id, must_be_open=False)
    case = _case(visit, lock=True)
    if case is None or not case.locked_at:
        raise EmergencyConflict("Addenda are for a locked record. Edit the record instead.")
    if not text.strip():
        raise EmergencyError("Write the addendum.")
    MedicoLegalAddendum.objects.create(facility=facility, case=case, text=text.strip(), created_by=user)
    _audit(request, user, facility, "mlc.addendum_added", "medico_legal_case", case.pk)
    return case
