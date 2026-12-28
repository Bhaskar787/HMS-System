"""Read-only questions other modules may ask EMR (ADR-001: they call these,
never the EMR tables)."""

from apps.patients.selectors import visible_patient_queryset

from .models import ClinicalNote, Encounter, Prescription, Vitals

def visible_encounters(facility):
    """Encounters of this facility whose patient the caller may see
    (restricted and merged patients stay hidden, as in patient search)."""
    return Encounter.objects.filter(
        facility=facility, patient__in=visible_patient_queryset(facility)
    ).select_related("department", "practitioner__staff", "patient")


def encounter_for_appointment(appointment_id):
    return Encounter.objects.filter(appointment_id=appointment_id).first()


def encounter_for_walk_in_ticket(ticket_id):
    return Encounter.objects.filter(walk_in_ticket_id=ticket_id).first()


def encounter_summary(encounter_id):
    """Small header for other modules (billing's invoice header, pharmacy):
    no clinical content. None when not found."""
    row = (
        Encounter.objects.filter(pk=encounter_id)
        .values("id", "number", "encounter_type", "status", "facility_id", "department_id",
                "patient_id", "practitioner_id", "opened_at", "closed_at")
        .first()
    )
    return row



def vitals_for_encounter(encounter_id):
    """Every set for one visit, newest first, with who recorded it. Sets that were
    later corrected are still returned (history is kept) and marked by `corrections`."""
    return (
        Vitals.objects.filter(encounter_id=encounter_id)
        .select_related("created_by")
        .prefetch_related("corrections")
    )


def latest_vitals(encounter_id):
    """The newest set that has not been replaced by a correction, or None."""
    return vitals_for_encounter(encounter_id).filter(corrections__isnull=True).first()


def note_for_encounter(encounter_id):
    """The visit's note with its addenda and authors, or None."""
    return (
        ClinicalNote.objects.filter(encounter_id=encounter_id)
        .select_related("author__staff", "signed_by")
        .prefetch_related("addenda__author__staff")
        .first()
    )


def note_status(encounter_id) -> str:
    """"none", "draft" or "signed": lets the screen warn before Complete."""
    status = ClinicalNote.objects.filter(encounter_id=encounter_id).values_list("status", flat=True).first()
    return status or "none"


def prescriptions_for_encounter(encounter_id):
    """Every prescription of the visit (cancelled ones included, marked), newest first."""
    return (
        Prescription.objects.filter(encounter_id=encounter_id)
        .select_related("prescriber__staff")
        .prefetch_related("items")
    )


def prescription_for_dispense(prescription_id):
    """For pharmacy (ADR-001): an issued prescription with its lines and the patient,
    or None if it does not exist or was cancelled."""
    return (
        Prescription.objects.filter(pk=prescription_id, status=Prescription.Status.ISSUED)
        .select_related("encounter__patient", "prescriber__staff")
        .prefetch_related("items")
        .first()
    )