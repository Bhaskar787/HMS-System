"""Read-only questions other modules may ask EMR (ADR-001: they call these,
never the EMR tables)."""

from apps.patients.selectors import visible_patient_queryset

from .models import Encounter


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