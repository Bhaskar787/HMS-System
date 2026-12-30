"""Read-only questions about emergency visits, for this module and for others."""
from datetime import timedelta

from django.utils import timezone

from apps.identity.access import department_for_request, user_has_permission
from apps.patients.models import Patient
from apps.patients.selectors import authorized_patients

from .models import LEVELS, AdmissionRequest, BedStay, Disposition, EmergencySettings, EmergencyVisit


def settings_for(facility):
    return EmergencySettings.objects.select_related("department").filter(facility=facility).first()


def open_visit_count(facility) -> int:
    return EmergencyVisit.objects.filter(facility=facility, status=EmergencyVisit.Status.OPEN).count()


def died_in_emergency(patient) -> bool:
    return Disposition.objects.filter(visit__patient=patient, kind=Disposition.Kind.DEATH).exists()


def has_open_visit(patient) -> bool:
    return EmergencyVisit.objects.filter(patient=patient, status=EmergencyVisit.Status.OPEN).exists()


def pending_admission_requests(facility, patients):
    """For IPD: requests waiting for a bed, limited to the patients the caller may see."""
    return AdmissionRequest.objects.filter(
        facility=facility, status=AdmissionRequest.Status.PENDING, visit__patient__in=patients,
    ).select_related("visit__encounter", "visit__patient", "department", "requested_by__staff")


def visible_visits(request, facility):
    """Visits whose patient the caller may see under the shared patient privacy rules:
    restricted and merged records stay hidden, and staff with only a department role need
    an access grant for the patient."""
    visits = EmergencyVisit.objects.filter(facility=facility, patient__in=authorized_patients(request, facility))
    if not user_has_permission(request.user, "emergency.read", facility=facility):
        visits = visits.filter(encounter__department=department_for_request(request))
    return visits.select_related("encounter__practitioner__staff", "encounter__department", "patient")


def current_beds(visits) -> dict:
    """visit id -> its open bed stay, in one query."""
    return {stay.visit_id: stay for stay in BedStay.objects.filter(
        visit__in=[visit.pk for visit in visits], ended_at__isnull=True).select_related("bed")}


def visit_row(visit, *, settings, stay, now) -> dict:
    """What the board shows for one visit. The clock runs from arrival until a doctor takes
    the visit (or it closes); the target is the facility's own, or absent."""
    encounter = visit.encounter
    seen_at = encounter.consultation_started_at
    level = visit.current_level
    target = getattr(settings, f"target_minutes_{level}") if settings and level else None
    due_at = visit.arrived_at + timedelta(minutes=target) if target is not None else None
    waited_until = seen_at or visit.closed_at or now
    patient = visit.patient
    return {
        "id": visit.pk, "encounter_id": encounter.pk, "number": encounter.number, "status": visit.status,
        "patient": {"id": patient.pk, "uhid": patient.uhid, "name": patient.name, "sex": patient.sex,
                    "dob": patient.dob, "dob_is_estimated": patient.dob_is_estimated, "status": patient.status},
        "is_unknown": patient.status == Patient.Status.UNKNOWN,
        "complaint": visit.complaint, "arrival_mode": visit.arrival_mode,
        "arrived_at": visit.arrived_at, "seen_at": seen_at, "closed_at": visit.closed_at,
        "level": level, "target_minutes": target, "due_at": due_at,
        "waiting_seconds": max(0, int((waited_until - visit.arrived_at).total_seconds())),
        "breached": bool(due_at and visit.status == EmergencyVisit.Status.OPEN and not seen_at and now > due_at),
        "doctor_id": encounter.practitioner_id,
        "doctor_name": encounter.practitioner.staff.full_name if encounter.practitioner_id else "",
        "bed": {"id": stay.bed_id, "code": stay.bed.code, "since": stay.started_at} if stay else None,
    }


def visit_rows(visits, facility, now=None) -> list[dict]:
    visits = list(visits)
    now, settings, beds = now or timezone.now(), settings_for(facility), current_beds(visits)
    return [visit_row(visit, settings=settings, stay=beds.get(visit.pk), now=now) for visit in visits]


def board(request, facility, now=None) -> dict:
    """Open visits: not yet triaged first (their risk is unknown), then by level, and the
    longest wait first within a level."""
    now = now or timezone.now()
    rows = visit_rows(visible_visits(request, facility).filter(status=EmergencyVisit.Status.OPEN), facility, now)
    rows.sort(key=lambda row: (row["level"] or 0, row["arrived_at"], str(row["id"])))
    return {
        "now": now, "visits": rows,
        # Open visits this user may not see, as a bare count, so nobody assumes the ER is empty.
        "hidden_count": open_visit_count(facility) - len(rows),
        "counts": {str(level): sum(row["level"] == level for row in rows) for level in LEVELS},
        "untriaged": sum(row["level"] is None for row in rows),
        "breached": sum(row["breached"] for row in rows),
    }


def beds_with_occupancy(request, facility, beds) -> list[dict]:
    """Every bed. An occupied bed always shows as occupied, but names its patient only to
    a user who may see that patient."""
    stays = {stay.bed_id: stay for stay in BedStay.objects.filter(facility=facility, ended_at__isnull=True)}
    visits = {visit.pk: visit for visit in visible_visits(request, facility).filter(
        pk__in=[stay.visit_id for stay in stays.values()])}
    rows = []
    for bed in beds:
        stay = stays.get(bed.pk)
        visit = visits.get(stay.visit_id) if stay else None
        rows.append({
            "id": bed.pk, "code": bed.code, "name": bed.name, "is_active": bed.is_active,
            "occupied": stay is not None, "since": stay.started_at if stay else None,
            "visit_id": visit.pk if visit else None, "visit_number": visit.encounter.number if visit else "",
            "patient_name": visit.patient.name if visit else "",
        })
    return rows
