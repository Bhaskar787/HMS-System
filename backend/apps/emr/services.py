"""Encounter rules. Views only translate HTTP; every rule lives here.

Life of an OPD encounter (OPD/EMR plan):

    open  --doctor starts-->  in_consultation  --doctor completes-->  completed
    open  --visit cancelled / no-show-->  cancelled

The appointment and walk-in modules call these functions inside their own
transactions, passing plain values from their own rows (a Visit). This module
never reads their tables (ADR-001). When the "emr" module is switched off for a
facility, nothing is opened and the functions return None.
"""

import datetime as dt

from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from apps.charges.services import capture_charge, release_source
from apps.core.models import Facility, FacilityModule
from apps.core.modules import is_module_enabled
from apps.core.services import next_number
from apps.identity.models import PractitionerProfile
from apps.platform_ops.outbox import emit_event

from .bsdate import bs_year
from .models import (
    VITAL_FIELDS, VITAL_LIMITS, ClinicalNote, Diagnosis, DiagnosisCode, Encounter, NoteAddendum, Prescription,
    PrescriptionItem, Vitals,
)

MODULE = "emr"
RECORDED = "Care is already recorded for this visit, so it cannot be cancelled. Close it with an outcome instead."


class EncounterError(Exception):
    """An encounter rule said no."""


class CareRecorded(EncounterError):
    """The visit already holds clinical records, so it cannot be cancelled."""


@dataclass(frozen=True)
class Visit:
    """Who, where and which source row: everything needed to open an encounter."""

    facility_id: int
    department_id: int
    patient_id: object            # Patient primary key (UUID)
    practitioner_id: int
    appointment_id: int | None = None
    walk_in_ticket_id: int | None = None
    fee_collected: bool = False   # the consultation was already paid where it was booked

    def source(self):
        return _source(self.appointment_id, self.walk_in_ticket_id)


def _source(appointment_id=None, walk_in_ticket_id=None):
    if (appointment_id is None) == (walk_in_ticket_id is None):
        raise EncounterError("An encounter comes from exactly one appointment or one walk-in ticket.")
    if appointment_id is not None:
        return {"appointment_id": appointment_id}
    return {"walk_in_ticket_id": walk_in_ticket_id}


def _locked(**source):
    return Encounter.objects.select_for_update().filter(**source).first()


def encounter_number(bs_year_value: int, sequence: int, encounter_type: str = Encounter.Type.OPD) -> str:
    """OP-2083-0001234 (report page 29)."""
    return f"{encounter_type}-{bs_year_value}-{sequence:07d}"


def _lock_enabled(facility) -> bool:
    """Whether EMR is on, serialized against switching it off without blocking other encounters."""
    from apps.scheduling.services import _share_lock
    flag = FacilityModule.objects.filter(facility=facility, module_id=MODULE).first()
    if not flag:
        return False
    _share_lock(FacilityModule, flag.pk)
    return is_module_enabled(facility, MODULE)


@transaction.atomic
def open_encounter(visit: Visit, now=None):
    """The patient has arrived: open the visit folder, or return the one already open
    for this appointment or ticket (safe to call twice). Gap-free number per facility,
    restarting each BS year."""
    source = visit.source()
    facility = Facility.objects.get(pk=visit.facility_id)
    if not _lock_enabled(facility):
        return None
    # A source may not have an encounter row yet. Lock its stable identity first.
    from django.db import connection
    key = next(iter(source.items()))
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                       [f"emr:{key[0]}:{key[1]}"])
    existing = _locked(**source)
    if existing is not None:
        if (existing.facility_id, existing.department_id, existing.patient_id, existing.practitioner_id) != (
            visit.facility_id, visit.department_id, visit.patient_id, visit.practitioner_id
        ):
            raise EncounterError("The visit source does not match its existing encounter.")
        return existing

    now = now or timezone.now()
    year = bs_year(now)
    sequence = next_number(scope=facility.code, series_type=f"ENC-{Encounter.Type.OPD}-{year}")
    encounter = Encounter.objects.create(
        facility=facility, department_id=visit.department_id, patient_id=visit.patient_id,
        practitioner_id=visit.practitioner_id, encounter_type=Encounter.Type.OPD,
        number=encounter_number(year, sequence), bs_year=year,
        status=Encounter.Status.OPEN, opened_at=now, **source,
    )
    if not visit.fee_collected:
        department = encounter.department
        capture_charge(
            facility=facility, patient=encounter.patient, source_module=MODULE, source_type="encounter", source_id=encounter.pk,
            charge_key="consultation", service_code=f"OPD-CONSULT-{department.code}",
            description=f"Consultation, {department.name}", occurred_at=now)
    return encounter


def _release_consultation(encounter, reason):
    release_source(facility=encounter.facility, source_module=MODULE, source_type="encounter", source_id=encounter.pk,
                   reason=reason or "Visit cancelled")


@transaction.atomic
def start_consultation(visit: Visit, now=None):
    """The doctor has called the patient in: open -> in consultation.
    Opens the encounter first if it is missing (for example, a patient who arrived
    before EMR was switched on)."""
    encounter = open_encounter(visit, now=now)
    if encounter is None:
        return None
    encounter = _locked(pk=encounter.pk)
    if encounter.status == Encounter.Status.IN_CONSULTATION:
        return encounter
    if encounter.status != Encounter.Status.OPEN:
        raise EncounterError(f"Encounter {encounter.number} is '{encounter.status}' and cannot be started.")
    encounter.status = Encounter.Status.IN_CONSULTATION
    encounter.consultation_started_at = now or timezone.now()
    encounter.save(update_fields=["status", "consultation_started_at"])
    return encounter


@transaction.atomic
def complete(visit: Visit, now=None):
    """The doctor has finished: the encounter is closed. Nothing more is added to it,
    later only addenda to signed notes."""
    encounter = _locked(**visit.source())
    if encounter is None:
        raise EncounterError("The encounter has not been opened.")
    if (encounter.facility_id, encounter.department_id, encounter.patient_id, encounter.practitioner_id) != (
        visit.facility_id, visit.department_id, visit.patient_id, visit.practitioner_id
    ):
        raise EncounterError("The visit source does not match its existing encounter.")
    if encounter.status == Encounter.Status.COMPLETED:
        return encounter
    if encounter.status != Encounter.Status.IN_CONSULTATION:
        raise EncounterError(f"Encounter {encounter.number} is '{encounter.status}' and cannot be completed.")
    now = now or timezone.now()
    encounter.status = Encounter.Status.COMPLETED
    encounter.consultation_started_at = encounter.consultation_started_at or now
    encounter.closed_at = now
    encounter.save(update_fields=["status", "consultation_started_at", "closed_at"])
    emit_event(facility=encounter.facility, event_type="encounter.completed", aggregate_type="encounter", aggregate_id=encounter.pk, payload={"number": encounter.number, "encounter_type": encounter.encounter_type})
    return encounter


@transaction.atomic
def cancel(*, appointment_id=None, walk_in_ticket_id=None, reason="", now=None):
    """The visit was cancelled or the patient never came in: cancel the encounter if it
    is still only open. Records are cancelled, never deleted.
    Returns the encounter, or None when there is none."""
    encounter = _locked(**_source(appointment_id, walk_in_ticket_id))
    if encounter is None or encounter.status == Encounter.Status.CANCELLED:
        return encounter
    if encounter.status != Encounter.Status.OPEN:
        raise EncounterError(
            f"Encounter {encounter.number} is '{encounter.status}': the doctor has seen the patient, "
            "so it cannot be cancelled."
        )
    encounter.status = Encounter.Status.CANCELLED
    encounter.cancelled_at = now or timezone.now()
    encounter.cancel_reason = reason[:200]
    encounter.save(update_fields=["status", "cancelled_at", "cancel_reason"])
    _release_consultation(encounter, reason)
    return encounter


@transaction.atomic
def cancel_open_for_walk_in_tickets(ticket_ids, reason, now=None) -> int:
    """Nightly no-show run: cancel the still-open encounters of these tickets.
    Returns how many were cancelled."""
    rows = Encounter.objects.filter(walk_in_ticket_id__in=list(ticket_ids), status=Encounter.Status.OPEN)
    for encounter in rows.select_for_update(of=("self",)).select_related("facility"):
        _release_consultation(encounter, reason)
    return rows.update(status=Encounter.Status.CANCELLED, cancelled_at=now or timezone.now(), cancel_reason=reason[:200],
             updated_at=timezone.now())


# ---------------------------------------------------------------- visits without a booking (ER, IPD)

@transaction.atomic
def open_direct_encounter(*, facility, department, patient, encounter_type, practitioner=None, now=None):
    """Open a visit that has no appointment or walk-in ticket. The calling module owns the
    rule that prevents duplicates (e.g. one open emergency visit per patient). Numbered
    like OPD: gap-free per facility and type, restarting each BS year."""
    if encounter_type == Encounter.Type.OPD:
        raise EncounterError("An OPD encounter comes from an appointment or a walk-in ticket.")
    if not _lock_enabled(facility):
        raise EncounterError("Switch on the EMR module first: the visit's clinical record is kept there.")
    now = now or timezone.now()
    year = bs_year(now)
    sequence = next_number(scope=facility.code, series_type=f"ENC-{encounter_type}-{year}")
    return Encounter.objects.create(
        facility=facility, department=department, patient=patient, practitioner=practitioner,
        encounter_type=encounter_type, number=encounter_number(year, sequence, encounter_type), bs_year=year,
        status=Encounter.Status.OPEN, opened_at=now,
    )


def _active_direct(encounter_id):
    encounter = _active_encounter(encounter_id)
    if encounter.encounter_type == Encounter.Type.OPD:
        raise EncounterError("An OPD visit is managed by its appointment or walk-in ticket.")
    return encounter


@transaction.atomic
def assign_practitioner(encounter_id, *, practitioner, now=None):
    """A doctor takes the visit, or takes it over: from now on only they write its note,
    diagnoses and prescriptions. The first doctor starts the consultation."""
    encounter = _active_direct(encounter_id)
    encounter.practitioner = practitioner
    encounter.status = Encounter.Status.IN_CONSULTATION
    encounter.consultation_started_at = encounter.consultation_started_at or now or timezone.now()
    encounter.save(update_fields=["practitioner", "status", "consultation_started_at"])
    return encounter


@transaction.atomic
def close_direct_encounter(encounter_id, now=None):
    """The visit is over. It may close before a doctor took it (the patient left)."""
    encounter = _active_direct(encounter_id)
    encounter.status = Encounter.Status.COMPLETED
    encounter.closed_at = now or timezone.now()
    encounter.save(update_fields=["status", "closed_at"])
    return encounter


@transaction.atomic
def cancel_direct_encounter(encounter_id, *, reason, now=None):
    """The visit was registered by mistake. Refused once anything clinical is recorded; the
    calling module checks its own records and who may do this."""
    encounter = _active_direct(encounter_id)
    if (encounter.vitals.exists() or encounter.diagnoses.exists() or encounter.prescriptions.exists()
            or encounter.laboratory_orders.exists()
            or ClinicalNote.objects.filter(encounter=encounter).exists()):
        raise CareRecorded(RECORDED)
    encounter.status = Encounter.Status.CANCELLED
    encounter.cancelled_at = now or timezone.now()
    encounter.cancel_reason = reason[:200]
    encounter.save(update_fields=["status", "cancelled_at", "cancel_reason"])
    return encounter


# ---------------------------------------------------------------- vitals

def _active_encounter(encounter_id):
    """Lock the encounter and make sure clinical records may still be added to it."""
    encounter = Encounter.objects.select_for_update().filter(pk=encounter_id).first()
    if encounter is None:
        raise EncounterError("Encounter not found.")
    if encounter.status not in Encounter.ACTIVE:
        raise EncounterError(
            f"Encounter {encounter.number} is '{encounter.status}'. Records can only be added to an open visit."
        )
    return encounter


@transaction.atomic
def record_vitals(encounter_id, *, values, recorded_by=None, taken_at=None, note="", corrects_id=None, now=None):
    """Add one set of vitals. Never edits an earlier set: to fix a mistake, pass the
    wrong set's id as corrects_id and the right values."""
    encounter = _active_encounter(encounter_id)
    now = now or timezone.now()
    taken_at = taken_at or now
    if taken_at > now + dt.timedelta(minutes=5):
        raise EncounterError("Vitals cannot be recorded for a time in the future.")
    if taken_at < encounter.opened_at - dt.timedelta(minutes=5):
        raise EncounterError("Vitals cannot be timed before the patient arrived.")

    measured = {field: values.get(field) for field in VITAL_FIELDS if values.get(field) is not None}
    if not measured:
        raise EncounterError("Enter at least one measurement.")
    for field, value in measured.items():
        low, high = VITAL_LIMITS[field]
        if not low <= value <= high:
            raise EncounterError(f"{field} {value} looks wrong: it must be between {low} and {high}.")
    systolic, diastolic = measured.get("bp_systolic"), measured.get("bp_diastolic")
    if (systolic is None) != (diastolic is None):
        raise EncounterError("Blood pressure needs both numbers (for example 120/80).")
    if systolic is not None and diastolic >= systolic:
        raise EncounterError("The lower blood pressure number must be smaller than the upper one.")

    corrects = None
    if corrects_id is not None:
        corrects = Vitals.objects.filter(pk=corrects_id, encounter=encounter).first()
        if corrects is None:
            raise EncounterError("The vitals being corrected belong to another visit or do not exist.")
        if corrects.corrections.exists():
            raise EncounterError("That set was already corrected. Correct the newest set instead.")

    return Vitals.objects.create(
        encounter=encounter, taken_at=taken_at, note=note[:200], corrects=corrects,
        created_by=recorded_by, **measured,
    )



# ---------------------------------------------------------------- doctor's note

NOTE_FIELDS = ("chief_complaint", "history", "examination", "assessment", "plan")


class NoteVersionConflict(EncounterError):
    """Someone saved the note after you opened it."""


def _note_encounter(encounter_id):
    """The note may be written while the visit is open, and finished after the doctor has
    pressed Complete. A cancelled visit takes no note."""
    encounter = Encounter.objects.select_for_update().filter(pk=encounter_id).first()
    if encounter is None:
        raise EncounterError("Encounter not found.")
    if encounter.status == Encounter.Status.CANCELLED:
        raise EncounterError(f"Encounter {encounter.number} was cancelled and takes no note.")
    return encounter


def _own_draft(encounter, practitioner_id):
    if practitioner_id != encounter.practitioner_id:
        raise EncounterError(
            "Only the visit's doctor writes its note."
        )
    return ClinicalNote.objects.select_for_update().filter(encounter=encounter).first()


def _check_version(note, expected_version):
    if expected_version != note.version:
        raise NoteVersionConflict(
            f"The note was saved by someone else (now version {note.version}). Reload it before saving."
        )


@transaction.atomic
def save_note_draft(encounter_id, *, practitioner_id, fields, expected_version=None, user=None):
    """Create the note, or update the draft. On update, pass the version you loaded;
    if the note changed since, nothing is saved (NoteVersionConflict)."""
    encounter = _note_encounter(encounter_id)
    note = _own_draft(encounter, practitioner_id)
    cleaned = {name: (fields.get(name) or "").strip() for name in NOTE_FIELDS if name in fields}
    if note is None:
        return ClinicalNote.objects.create(encounter=encounter, author_id=practitioner_id, created_by=user, **cleaned)
    if note.is_signed:
        raise EncounterError("This note is signed and locked. Add an addendum instead.")
    _check_version(note, expected_version)
    note.author_id = practitioner_id  # an emergency visit's draft may pass to the next doctor
    for name, value in cleaned.items():
        setattr(note, name, value)
    note.version += 1
    note.save()
    return note


@transaction.atomic
def sign_note(encounter_id, *, practitioner_id, expected_version, user=None, now=None):
    """Sign the draft: from now on it never changes (report p. 17 to 18)."""
    encounter = _note_encounter(encounter_id)
    note = _own_draft(encounter, practitioner_id)
    if note is None:
        raise EncounterError("There is no note to sign yet.")
    if note.is_signed:
        raise EncounterError("This note is already signed.")
    _check_version(note, expected_version)
    if not note.chief_complaint:
        raise EncounterError("Write the chief complaint before signing.")
    note.author_id = practitioner_id
    note.status = ClinicalNote.Status.SIGNED
    note.signed_at = now or timezone.now()
    note.signed_by = user
    note.version += 1
    note.save()
    return note


@transaction.atomic
def add_addendum(encounter_id, *, practitioner_id, text, user=None):
    """Append to a signed note by its treating author only."""
    encounter = _note_encounter(encounter_id)
    if practitioner_id != encounter.practitioner_id:
        raise EncounterError("Only the visit’s doctor can add to this note.")
    note = ClinicalNote.objects.select_for_update().filter(encounter=encounter).first()
    if note is None or not note.is_signed:
        raise EncounterError("Addenda are added to a signed note. Edit the draft instead.")
    text = (text or "").strip()
    if not text:
        raise EncounterError("Write the addendum text.")
    return NoteAddendum.objects.create(note=note, author_id=practitioner_id, text=text, created_by=user)



# ---------------------------------------------------------------- prescriptions

MAX_PRESCRIPTION_LINES = 20
ITEM_FIELDS = ("drug_name", "strength", "form", "dose", "route", "frequency", "duration_days", "quantity",
               "instructions", "controlled")


def check_controlled_prescriber(doctor, now):
    if not doctor.registration_no.strip():
        raise EncounterError("A controlled drug needs the doctor's council registration number on file.")
    if doctor.valid_until and doctor.valid_until < timezone.localtime(now).date():
        raise EncounterError("The doctor's council registration has expired; controlled drugs cannot be prescribed.")


@transaction.atomic
def issue_prescription(encounter_id, *, practitioner_id, items, advice="", user=None, now=None):
    """Issue a prescription with all its lines in one step. It is never edited afterwards."""
    encounter = _active_encounter(encounter_id)
    if practitioner_id != encounter.practitioner_id:
        raise EncounterError("Only the visit's doctor can prescribe for this visit.")
    if not items:
        raise EncounterError("Add at least one medicine.")
    if len(items) > MAX_PRESCRIPTION_LINES:
        raise EncounterError(f"A prescription holds at most {MAX_PRESCRIPTION_LINES} medicines.")

    seen = set()
    for item in items:
        key = (item["drug_name"].strip().casefold(), (item.get("strength") or "").strip().casefold())
        if key in seen:
            raise EncounterError(f"{item['drug_name']} {item.get('strength', '')} is listed twice.".replace("  ", " "))
        seen.add(key)

    now = now or timezone.now()
    doctor = PractitionerProfile.objects.get(pk=practitioner_id)
    if any(item.get("controlled") for item in items):
        check_controlled_prescriber(doctor, now)

    prescription = Prescription.objects.create(
        encounter=encounter, prescriber=doctor, prescriber_council=doctor.council,
        prescriber_registration_no=doctor.registration_no, issued_at=now, advice=advice.strip()[:500],
        created_by=user,
    )
    PrescriptionItem.objects.bulk_create([
        PrescriptionItem(
            prescription=prescription, line_no=number,
            **{name: (item[name].strip() if isinstance(item.get(name), str) else item[name])
               for name in ITEM_FIELDS if name in item},
        )
        for number, item in enumerate(items, start=1)
    ])
    return prescription


@transaction.atomic
def cancel_prescription(prescription_id, *, encounter_id, practitioner_id, reason, user=None, now=None):
    """Cancel an issued prescription (wrong medicine, wrong dose). Only its prescriber may, or
    the doctor who has since taken over the visit (emergency handover).
    The record stays, marked cancelled.
    Once pharmacy exists, a prescription already dispensed will not be cancellable."""
    prescription = (
        Prescription.objects.select_for_update(of=("self",)).select_related("encounter")
        .filter(pk=prescription_id, encounter_id=encounter_id).first()
    )
    if prescription is None:
        raise EncounterError("Prescription not found.")
    if prescription.status == Prescription.Status.CANCELLED:
        raise EncounterError("This prescription is already cancelled.")
    if practitioner_id not in (prescription.prescriber_id, prescription.encounter.practitioner_id):
        raise EncounterError("Only the doctor who issued this prescription can cancel it.")
    reason = (reason or "").strip()
    if not reason:
        raise EncounterError("Give a reason for cancelling.")
    prescription.status = Prescription.Status.CANCELLED
    prescription.cancelled_at = now or timezone.now()
    prescription.cancel_reason = reason[:200]
    prescription.save(update_fields=["status", "cancelled_at", "cancel_reason"])
    return prescription



# ---------------------------------------------------------------- diagnoses

@transaction.atomic
def add_diagnosis(encounter_id, *, practitioner_id, code_id=None, text="", is_primary=False, user=None):
    """Record a diagnosis: a code from the list, the doctor's own words, or both.

    Same timing as the note: while the visit is open, and still after Complete, but never
    on a cancelled visit. Only the visit's doctor. One primary diagnosis per visit, and the
    same code only once."""
    encounter = _note_encounter(encounter_id)
    if practitioner_id != encounter.practitioner_id:
        raise EncounterError("Only the visit's doctor records its diagnoses.")
    text = (text or "").strip()
    code = None
    if code_id is not None:
        code = DiagnosisCode.objects.filter(pk=code_id, is_active=True).first()
        if code is None:
            raise EncounterError("That diagnosis code is not in the active code list.")
    if code is None and not text:
        raise EncounterError("Choose a code or write the diagnosis.")

    active = Diagnosis.objects.select_for_update().filter(encounter=encounter, status=Diagnosis.Status.ACTIVE)
    if is_primary and active.filter(is_primary=True).exists():
        raise EncounterError("This visit already has a primary diagnosis. Remove it first or add this one as secondary.")
    if code is not None and active.filter(code=code).exists():
        raise EncounterError(f"{code.code} is already recorded for this visit.")

    return Diagnosis.objects.create(
        encounter=encounter, author_id=practitioner_id, code=code,
        code_system=code.system if code else "", code_value=code.code if code else "",
        code_title=code.title if code else "", text=text[:500], is_primary=is_primary, created_by=user,
    )


@transaction.atomic
def remove_diagnosis(diagnosis_id, *, encounter_id, practitioner_id, reason, user=None, now=None):
    """Take back a wrong diagnosis. It stays in the history, marked removed with the reason."""
    diagnosis = Diagnosis.objects.select_for_update().filter(pk=diagnosis_id, encounter_id=encounter_id).first()
    if diagnosis is None:
        raise EncounterError("Diagnosis not found.")
    encounter = _note_encounter(encounter_id)
    if practitioner_id != encounter.practitioner_id:
        raise EncounterError("Only the visit's doctor changes its diagnoses.")
    if diagnosis.status == Diagnosis.Status.REMOVED:
        raise EncounterError("This diagnosis was already removed.")
    reason = (reason or "").strip()
    if not reason:
        raise EncounterError("Give a reason for removing the diagnosis.")
    diagnosis.status = Diagnosis.Status.REMOVED
    diagnosis.removed_at = now or timezone.now()
    diagnosis.removed_reason = reason[:200]
    diagnosis.save(update_fields=["status", "removed_at", "removed_reason"])
    return diagnosis
