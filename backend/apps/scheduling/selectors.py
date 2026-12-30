"""Read-only lookups that other modules (e.g. the patient portal) may call,
so they don't query scheduling's tables themselves."""

from zoneinfo import ZoneInfo

from django.db.models import Exists, F, IntegerField, OuterRef, Q
from django.db.models.functions import Cast, Extract, ExtractWeekDay, TruncDate, TruncTime
from django.utils import timezone

from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile

from .models import Appointment, DoctorSchedule, Slot


def eligible_slots(*, future_only=True):
    """The common eligibility boundary for discovery and transactional booking."""
    tz = ZoneInfo("Asia/Kathmandu")
    today = timezone.localdate()
    roles = RoleAssignment.objects.filter(
        user_id=OuterRef("practitioner__staff__user_id"), group__name="Doctor",
        facility_id=OuterRef("facility_id"), revoked_at__isnull=True,
        valid_from__lte=today,
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=OuterRef("slot_day"))).filter(
        Q(department__isnull=True) | Q(department_id=OuterRef("department_id"))
    )
    return Slot.objects.annotate(
        slot_day=TruncDate("start_at", tzinfo=tz),
        slot_end_day=TruncDate("end_at", tzinfo=tz),
        slot_weekday=ExtractWeekDay("start_at", tzinfo=tz),
        slot_clock=TruncTime("start_at", tzinfo=tz),
        end_clock=TruncTime("end_at", tzinfo=tz),
        doctor_role=Exists(roles),
    ).annotate(
        elapsed_seconds=Cast(Extract("end_at", "epoch") - Extract("start_at", "epoch"), IntegerField()),
        offset_seconds=Cast(Extract("slot_clock", "epoch") - Extract("schedule__start_time", "epoch"), IntegerField()),
    ).annotate(
        grid_offset=F("offset_seconds") % (F("schedule__slot_minutes") * 60),
    ).filter(
        is_blocked=False,
        facility__is_active=True, department__is_active=True,
        department__facility_id=F("facility_id"),
        schedule__is_active=True, schedule__facility_id=F("facility_id"),
        schedule__department_id=F("department_id"),
        schedule__practitioner_id=F("practitioner_id"),
        practitioner__staff__status=StaffProfile.Status.ACTIVE,
        practitioner__staff__user__is_active=True,
        practitioner__staff__facility_id=F("facility_id"),
        doctor_role=True, schedule__valid_from__lte=F("slot_day"),
        slot_weekday=F("schedule__weekday") + 1,
        slot_clock__gte=F("schedule__start_time"),
        end_clock__lte=F("schedule__end_time"), slot_day=F("slot_end_day"),
        elapsed_seconds=F("schedule__slot_minutes") * 60, grid_offset=0,
    ).filter(
        Q(schedule__valid_to__isnull=True) | Q(schedule__valid_to__gte=F("slot_day"))
    ).filter(
        Q(practitioner__valid_until__isnull=True) | Q(practitioner__valid_until__gte=F("slot_day"))
    ).filter(**({"start_at__gt": timezone.now()} if future_only else {}))


def available_slots():
    now = timezone.now()
    occupied = Appointment.objects.filter(status__in=[
        Appointment.Status.BOOKED, Appointment.Status.CHECKED_IN, Appointment.Status.IN_CONSULTATION
    ]).values("slot_id")
    holds = Appointment.objects.filter(status=Appointment.Status.HELD, hold_expires_at__gt=now).values("slot_id")
    return eligible_slots().exclude(pk__in=occupied).exclude(pk__in=holds)


def bookable_doctors(today=None, facility_id=None, department_id=None):
    slots = available_slots()
    if today:
        slots = slots.filter(slot_day__gte=today)
    if facility_id is not None:
        slots = slots.filter(facility_id=facility_id)
    if department_id is not None:
        slots = slots.filter(department_id=department_id)
    return PractitionerProfile.objects.filter(pk__in=slots.values("practitioner_id")).select_related(
        "staff", "staff__department"
    ).order_by("staff__full_name")


def appointments_for_patient(patient_id):
    """All of one patient's appointments, newest slot first."""
    return (
        Appointment.objects.filter(patient_id=patient_id)
        .select_related("slot", "slot__department", "practitioner__staff")
        .order_by("-slot__start_at", "-pk")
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
            practitioner__staff__user__is_active=True,
            practitioner__staff__facility_id=facility_id,
            facility__is_active=True, department__is_active=True,
            department__facility_id=facility_id,
        )
        .filter(Exists(RoleAssignment.objects.filter(
            user_id=OuterRef("practitioner__staff__user_id"), facility_id=facility_id,
            group__name="Doctor", revoked_at__isnull=True, valid_from__lte=to_date,
        ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=from_date)).filter(
            Q(department__isnull=True) | Q(department_id=OuterRef("department_id"))
        )))
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=from_date))
        .filter(Q(practitioner__valid_until__isnull=True) | Q(practitioner__valid_until__gte=from_date))
        .select_related("facility", "department", "practitioner__staff")
        .order_by("start_time", "pk")
    )


def has_active_appointment(patient_id, practitioner_id, day, *, exclude_appointment_id=None):
    """True if the patient has a live appointment with this doctor on this day.
    A held booking whose 10 minutes are over does not count."""
    live_hold = Q(status=Appointment.Status.HELD, hold_expires_at__gt=timezone.now())
    appointments = Appointment.objects.filter(
        patient_id=patient_id, practitioner_id=practitioner_id, appointment_date=day
    )
    if exclude_appointment_id is not None:
        appointments = appointments.exclude(pk=exclude_appointment_id)
    return (
        appointments
        .filter(Q(status__in=[s for s in Appointment.ACTIVE if s != Appointment.Status.HELD]) | live_hold)
        .exists()
    )


def visit_conflict(patient_id, practitioner_id, day, *, exclude_appointment_id=None):
    """Shared day-level conflict check. Mutators must first lock the practitioner.

    A live hold occupies a visit. Expired holds and terminal records do not.
    Different practitioners remain independent, including across departments.
    """
    from apps.queue.selectors import has_active_walk_in_ticket

    if has_active_appointment(patient_id, practitioner_id, day,
                              exclude_appointment_id=exclude_appointment_id):
        return "appointment"
    if has_active_walk_in_ticket(patient_id, practitioner_id, day):
        return "walk_in"
    return None

def sessions_on(department_id, day, *, facility_id):
    """Active sessions of both types that run in one department on one day, with the
    doctor (used by the waiting-hall board)."""
    return (
        DoctorSchedule.objects.filter(
            department_id=department_id, facility_id=facility_id,
            practitioner__staff__facility_id=facility_id, is_active=True, weekday=(day.weekday() + 1) % 7,
            valid_from__lte=day, practitioner__staff__status=StaffProfile.Status.ACTIVE,
        )
        .filter(Q(valid_to__isnull=True) | Q(valid_to__gte=day))
        .select_related("practitioner__staff")
        .order_by("practitioner__staff__full_name", "start_time")
    )


def board_appointments(department_id, day, *, facility_id):
    """Arrived and in-consultation appointments in one department on one day, as plain
    values with no patient data at all (for the public waiting-hall board)."""
    return (
        Appointment.objects.filter(
            slot__department_id=department_id, slot__facility_id=facility_id,
            practitioner__staff__facility_id=facility_id, appointment_date=day,
            status__in=[Appointment.Status.CHECKED_IN, Appointment.Status.IN_CONSULTATION],
        )
        .order_by("slot__start_at")
        .values("practitioner_id", "status", "slot__start_at")
    )
