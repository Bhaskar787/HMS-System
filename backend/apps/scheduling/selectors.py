"""Read-only lookups that other modules (e.g. the patient portal) may call,
so they don't query scheduling's tables themselves."""

from django.db.models import Q
from django.utils import timezone

from apps.identity.models import PractitionerProfile, StaffProfile

from .models import Appointment, DoctorSchedule


def bookable_doctors(today=None):
    """Active doctors who have an active appointment schedule still valid today or later
    (walk-in-only doctors are not bookable online)."""
    today = today or timezone.localdate()
    with_schedule = (
        DoctorSchedule.objects.filter(is_active=True, session_type=DoctorSchedule.SessionType.APPOINTMENT)
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
        .values("practitioner_id")
    )
    return (
        PractitionerProfile.objects.filter(pk__in=with_schedule, staff__status=StaffProfile.Status.ACTIVE)
        .select_related("staff", "staff__department")
        .order_by("staff__full_name")
    )


def appointments_for_patient(patient_id):
    """All of one patient's appointments, newest slot first."""
    return (
        Appointment.objects.filter(patient_id=patient_id)
        .select_related("slot", "slot__department", "practitioner__staff")
        .order_by("-slot__start_at")
    )


def appointment_for_patient(patient_id, appointment_id):
    """One appointment, only if it belongs to this patient; otherwise None."""
    return appointments_for_patient(patient_id).filter(pk=appointment_id).first()

def walk_in_sessions(practitioner_id, facility_id, from_date, to_date):
    """Active walk-in sessions of one active doctor at one facility that are valid
    on at least one day between from_date and to_date (used by the queue module)."""
    return (
        DoctorSchedule.objects.filter(
            practitioner_id=practitioner_id, facility_id=facility_id, is_active=True,
            session_type=DoctorSchedule.SessionType.WALK_IN, valid_from__lte=to_date,
            practitioner__staff__status=StaffProfile.Status.ACTIVE,
        )
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=from_date))
        .filter(Q(practitioner__valid_until__isnull=True) | Q(practitioner__valid_until__gte=from_date))
        .select_related("facility", "department", "practitioner__staff")
        .order_by("start_time", "pk")
    )


def has_active_appointment(patient_id, practitioner_id, day):
    """True if the patient has a live appointment with this doctor on this day.
    A held booking whose 10 minutes are over does not count."""
    live_hold = Q(status=Appointment.Status.HELD, hold_expires_at__gt=timezone.now())
    return (
        Appointment.objects.filter(patient_id=patient_id, practitioner_id=practitioner_id, appointment_date=day)
        .filter(Q(status__in=[s for s in Appointment.ACTIVE if s != Appointment.Status.HELD]) | live_hold)
        .exists()
    )

def sessions_on(department_id, day):
    """Active sessions of both types that run in one department on one day, with the
    doctor (used by the waiting-hall board)."""
    return (
        DoctorSchedule.objects.filter(
            department_id=department_id, is_active=True, weekday=(day.weekday() + 1) % 7,
            valid_from__lte=day, practitioner__staff__status=StaffProfile.Status.ACTIVE,
        )
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=day))
        .select_related("practitioner__staff")
        .order_by("practitioner__staff__full_name", "start_time")
    )


def board_appointments(department_id, day):
    """Arrived and in-consultation appointments in one department on one day, as plain
    values with no patient data at all (for the public waiting-hall board)."""
    return (
        Appointment.objects.filter(
            slot__department_id=department_id, appointment_date=day,
            status__in=[Appointment.Status.CHECKED_IN, Appointment.Status.IN_CONSULTATION],
        )
        .order_by("slot__start_at")
        .values("practitioner_id", "status", "slot__start_at")
    )