"""Read-only lookups other modules may call instead of reading queue tables."""

from .models import WalkInTicket


def has_active_walk_in_ticket(patient_id, practitioner_id, day):
    """True if the patient holds a live walk-in ticket with this doctor on this day."""
    return WalkInTicket.objects.filter(
        patient_id=patient_id, practitioner_id=practitioner_id, session_date=day,
        status__in=WalkInTicket.ACTIVE,
    ).exists()