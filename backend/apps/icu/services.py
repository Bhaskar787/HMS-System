"""Intensive care rules. Views only translate HTTP. The lock on the admission is IPD's."""
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.emr import services as emr
from apps.ipd import nursing
from apps.ipd.models import Ward
from apps.ipd.services import (
    CLOCK_TOLERANCE, IpdConflict as IcuConflict, IpdError as IcuError, audit, correctable, hold_module, lock_admission, past_time,
    required,
)

from .models import FlowsheetEntry, IcuUnit, SofaScore, SOFA_PARTS, VENTILATOR_LIMITS
from .selectors import icu_periods, patients_in

MODULE = "icu"


# ---------------------------------------------------------------- setup

@transaction.atomic
def add_unit(*, facility, ward_id, kind, user, request=None, now=None):
    """Mark a ward as ICU or HDU from now on. Its patients are charted from this moment."""
    ward = Ward.objects.filter(pk=ward_id, facility=facility).first()
    if ward is None:
        raise IcuError("Choose a ward of this facility.")
    try:
        with transaction.atomic():
            unit = IcuUnit.objects.create(
                facility=facility, ward=ward, kind=kind, started_at=now or timezone.now(), created_by=user)
    except IntegrityError:
        raise IcuConflict("This ward is already marked as intensive care.") from None
    audit(request, user, facility, "icu.unit.added", "icu_unit", unit.pk, kind=kind)
    return unit


def _lock_unit(facility, unit_id):
    unit = IcuUnit.objects.select_for_update(of=("self",)).select_related("ward").filter(pk=unit_id, facility=facility).first()
    if unit is None:
        raise IcuError("This unit was not found.")
    if unit.ended_at is not None:
        raise IcuConflict("This ward is no longer marked as intensive care.")
    return unit


@transaction.atomic
def change_unit(*, facility, unit_id, kind, user, request=None):
    unit = _lock_unit(facility, unit_id)
    unit.kind = kind
    unit.save(update_fields=["kind"])
    audit(request, user, facility, "icu.unit.changed", "icu_unit", unit.pk, kind=kind)
    return unit


@transaction.atomic
def end_unit(*, facility, unit_id, user, request=None, now=None):
    """The ward stops being intensive care. Past charts stay as they are."""
    unit = _lock_unit(facility, unit_id)
    if patients_in(facility, [unit]).exists():
        raise IcuConflict("Patients are still in this unit. Move them first.")
    unit.ended_at = now or timezone.now()
    unit.save(update_fields=["ended_at"])
    audit(request, user, facility, "icu.unit.ended", "icu_unit", unit.pk)
    return unit


# ---------------------------------------------------------------- charting

def _open_chart(facility, admission_id, corrects_id):
    """New records are for patients who have not left the hospital; corrections are always accepted."""
    hold_module(facility, MODULE)
    return lock_admission(facility, admission_id, must_be_open=corrects_id is None)


def _time_in_unit(admission, value, *, now, what="The time"):
    """The moment of the record, which must fall in a stay in the unit."""
    at = past_time(value, now=now, earliest=admission.admitted_at, what=what)
    periods = icu_periods([admission], now)[admission.pk]
    if not any(start - CLOCK_TOLERANCE <= at <= end + CLOCK_TOLERANCE for _, start, end in periods):
        raise IcuError("The patient was not in intensive care at that time.")
    return at


def _newest(vitals):
    """The set that counts now: a ward nurse may have corrected this one already."""
    while (later := vitals.corrections.first()) is not None:
        vitals = later
    return vitals


@transaction.atomic
def record_entry(*, facility, admission_id, user, at=None, vitals=None, note="", ventilator_mode="", corrects_id=None,
                 verbal_not_testable=False, request=None, now=None, **values):
    """One set of observations. Vitals go to the EMR, where the ward and the doctor see them too.
    A correction may leave the vitals out: they then stay as they were, at the same time."""
    admission = _open_chart(facility, admission_id, corrects_id)
    corrects = correctable(admission.icu_entries.select_related("vitals"), corrects_id)
    note, ventilator_mode, now = note.strip(), ventilator_mode.strip(), now or timezone.now()
    vitals = {name: value for name, value in (vitals or {}).items() if value is not None}
    if corrects is not None:
        required(note, "Write what was wrong with the earlier entry.")
        at = corrects.at if at is None or (corrects.vitals_id and not vitals) else at
    at = _time_in_unit(admission, at, now=now)
    if not ventilator_mode and any(values.get(name) is not None for name in VENTILATOR_LIMITS):
        raise IcuError("Enter the ventilator mode with its settings.")
    eye, verbal, motor = (values.get(f"gcs_{part}") for part in ("eye", "verbal", "motor"))
    if eye or verbal or motor or verbal_not_testable:
        if not eye or not motor or bool(verbal) == bool(verbal_not_testable):
            raise IcuError("Enter all three parts of the GCS, or mark that speech cannot be tested.")
    if not (vitals or note or ventilator_mode or eye):
        raise IcuError("Enter at least one observation.")
    recorded = corrects.vitals if corrects else None
    if vitals:
        recorded = emr.record_vitals(
            admission.encounter_id, values=vitals, recorded_by=user, taken_at=at, now=now,
            corrects_id=_newest(corrects.vitals).pk if corrects and corrects.vitals else None)
    entry = FlowsheetEntry.objects.create(
        facility=facility, admission=admission, at=at, vitals=recorded, ventilator_mode=ventilator_mode, note=note,
        verbal_not_testable=verbal_not_testable, corrects=corrects, created_by=user, **values)
    audit(request, user, facility, "icu.entry.recorded", "admission", admission.pk, correction=corrects is not None)
    return entry


@transaction.atomic
def record_fluid(*, facility, admission_id, user, at=None, corrects_id=None, request=None, now=None, **fields):
    """The ward's own intake and output, opened to ICU staff for the time in the unit."""
    admission, now = _open_chart(facility, admission_id, corrects_id), now or timezone.now()
    if corrects_id is None or at is not None:
        at = _time_in_unit(admission, at, now=now)
    return nursing.record_fluid(
        facility=facility, admission_id=admission.pk, user=user, at=at, corrects_id=corrects_id, request=request, now=now, **fields)


@transaction.atomic
def record_sofa(*, facility, admission_id, user, at=None, note="", corrects_id=None, request=None, now=None, **scores):
    """Scores as chosen by staff, never worked out from other records."""
    admission = _open_chart(facility, admission_id, corrects_id)
    corrects, note = correctable(admission.sofa_scores.all(), corrects_id), note.strip()
    if corrects is not None:
        required(note, "Write what was wrong with the earlier score.")
    if all(scores.get(name) is None for name in SOFA_PARTS):
        raise IcuError("Choose at least one score.")
    row = SofaScore.objects.create(
        facility=facility, admission=admission, note=note, corrects=corrects, created_by=user,
        at=_time_in_unit(admission, at or (corrects.at if corrects else None), now=now or timezone.now()), **scores)
    audit(request, user, facility, "icu.sofa.recorded", "admission", admission.pk, correction=corrects is not None)
    return row
