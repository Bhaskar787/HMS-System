import datetime as dt

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.patients.models import Patient

from .models import Appointment, DoctorSchedule, Slot

HOLD_MINUTES = 10   #  online pre-payment holds the slot for 10 minutes
NO_SHOW_GRACE_MINUTES = 30   # a booked patient is a no-show 30 minutes after the slot starts

def _expire_stale_holds(**filters):
    """Turn holds whose 10 minutes are over into 'expired'. Returns how many."""
    return Appointment.objects.filter(
        status=Appointment.Status.HELD, hold_expires_at__lte=timezone.now(), **filters
    ).update(status=Appointment.Status.EXPIRED)

def weekday_of(day):
    """Return the weekday of a date as an integer, where Sunday is 0 and Saturday is 6."""
    return (day.weekday() + 1) % 7


@transaction.atomic
def generate_slots(from_date, to_date):
    """Create slots from active schedules for each day from from_date to to_date.
    Exact existing slots are reused; conflicting slots abort the whole generation."""
    if from_date > to_date:
        raise ValidationError("Slot generation start date must be on or before its end date.")

    tz = timezone.get_current_timezone()          # Asia/Kathmandu from settings
    created = 0

    schedules = DoctorSchedule.objects.filter(is_active=True).select_related(
        "facility", "department", "practitioner__staff"
    ).filter(valid_from__lte=to_date).filter(
        Q(valid_to__isnull=True) | Q(valid_to__gte=from_date)
    ).order_by("practitioner_id", "weekday", "start_time", "pk")
    for schedule in schedules:
        validate_schedule_scope(schedule)
        validate_no_overlapping_schedules(schedule, from_date, to_date)   # all session types, so they never overlap
        if schedule.is_walk_in:
            continue                                  # walk-in sessions give out tokens, not slots
        day = max(from_date, schedule.valid_from)
        last = min(to_date, schedule.valid_to or to_date)

        while day <= last:
            if weekday_of(day) == schedule.weekday:
                start = dt.datetime.combine(day, schedule.start_time, tzinfo=tz)
                session_end = dt.datetime.combine(day, schedule.end_time, tzinfo=tz)
                step = dt.timedelta(minutes=schedule.slot_minutes)

                while start + step <= session_end:
                    expected_end = start + step
                    slot, was_created = Slot.objects.get_or_create(
                        practitioner=schedule.practitioner,
                        start_at=start,
                        defaults={
                            "schedule": schedule,
                            "facility": schedule.facility,
                            "department": schedule.department,
                            "practitioner": schedule.practitioner,
                            "end_at": expected_end,
                        },
                    )
                    expected_values = (
                        schedule.pk,
                        schedule.facility_id,
                        schedule.department_id,
                        schedule.practitioner_id,
                        start,
                        expected_end,
                    )
                    actual_values = (
                        slot.schedule_id,
                        slot.facility_id,
                        slot.department_id,
                        slot.practitioner_id,
                        slot.start_at,
                        slot.end_at,
                    )
                    if not was_created and actual_values != expected_values:
                        raise ValidationError(
                            f"Slot generation conflict at {start.isoformat()}: an existing slot "
                            "belongs to a different schedule or has different scope or times."
                        )
                    created += was_created
                    start += step
            day += dt.timedelta(days=1)

    return created

def validate_schedule_scope(schedule):
    """Validate cross-model scope outside model.clean(), including bulk/import paths."""
    if schedule.department.facility_id != schedule.facility_id:
        raise ValidationError("Department must belong to the schedule facility.")
    staff = schedule.practitioner.staff
    if staff.facility_id != schedule.facility_id:
        raise ValidationError("Practitioner's staff facility must match the schedule facility.")
    if staff.department_id and staff.department_id != schedule.department_id:
        raise ValidationError("Practitioner's staff department must match the schedule department.")


def _weekday_occurs_between(start, end, weekday):
    """Return whether weekday (Sunday=0) occurs in the inclusive date range."""
    offset = (weekday - weekday_of(start)) % 7
    return start + dt.timedelta(days=offset) <= end


def validate_no_overlapping_schedules(schedule, from_date, to_date):
    """Reject intersecting active schedule windows for a practitioner.

    Date ranges are inclusive; clock intervals are half-open, so schedules
    where one ends exactly when another starts are adjacent and allowed.
    """
    effective_start = max(from_date, schedule.valid_from)
    effective_end = min(to_date, schedule.valid_to or to_date)
    if effective_start > effective_end:
        return

    others = DoctorSchedule.objects.filter(
        is_active=True,
        practitioner_id=schedule.practitioner_id,
        weekday=schedule.weekday,
        valid_from__lte=effective_end,
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=effective_start)).exclude(pk=schedule.pk)
    for other in others:
        common_start = max(effective_start, other.valid_from)
        common_end = min(effective_end, other.valid_to or effective_end)
        if (
            common_start <= common_end
            and _weekday_occurs_between(common_start, common_end, schedule.weekday)
            and schedule.start_time < other.end_time
            and other.start_time < schedule.end_time
        ):
            raise ValidationError(
                f"Active schedules {schedule.pk} and {other.pk} overlap for this practitioner "
                f"on {schedule.get_weekday_display()} between {common_start} and {common_end}."
            )


def validate_slot_scope(slot):
    """Reject stale or inconsistent copied scope before generating/bookings use it."""
    validate_schedule_scope(slot.schedule)
    if slot.department.facility_id != slot.facility_id:
        raise ValidationError("Department must belong to the slot facility.")
    if (slot.facility_id, slot.department_id, slot.practitioner_id) != (
        slot.schedule.facility_id, slot.schedule.department_id, slot.schedule.practitioner_id
    ):
        raise ValidationError("Slot facility, department, and practitioner must match its schedule.")
    staff = slot.practitioner.staff
    if staff.facility_id != slot.facility_id:
        raise ValidationError("Practitioner's staff facility must match the slot facility.")
    if staff.department_id and staff.department_id != slot.department_id:
        raise ValidationError("Practitioner's staff department must match the slot department.")


class BookingError(Exception):
    """The booking was refused. The message is safe to show staff."""


@transaction.atomic
def book(patient_id, slot_id, channel="counter", facility_id=None):
    # 1. Time lock: lock this slot row. A second person booking it at the same moment waits here.
    slot = Slot.objects.select_for_update().filter(pk=slot_id).first()
    if slot is None:
        raise BookingError("Slot not found.")
    if facility_id is not None and slot.facility_id != facility_id:
        raise BookingError("Slot is outside the selected facility.")
    if slot.is_blocked:
        raise BookingError("This slot is blocked (doctor unavailable).")
    if slot.start_at <= timezone.now():
        raise BookingError("This slot has already started.")
    try:
        validate_slot_scope(slot)
    except ValidationError as error:
        raise BookingError("This slot has inconsistent facility, department, or practitioner data.") from error
    try:
        patient = Patient.objects.get(
            pk=patient_id,
            registered_facility_id=slot.facility_id,
            is_restricted=False,
        )
        if patient.status == Patient.Status.MERGED:
            raise Patient.DoesNotExist
    except Patient.DoesNotExist as error:
        raise BookingError("Patient not found.") from error
    if patient.status == Patient.Status.DECEASED:
        raise BookingError("This patient is recorded as deceased and cannot be booked.")
    
        
    day = timezone.localtime(slot.start_at).date()

    # An old hold whose 10 minutes are over shouldn't block anyone
    _expire_stale_holds(slot=slot)
    _expire_stale_holds(patient_id=patient_id, practitioner_id=slot.practitioner_id, appointment_date=day)

    # 2. Clear messages for staff
    if Appointment.objects.filter(slot=slot, status__in=Appointment.ACTIVE).exists():
        raise BookingError("This slot is already booked.")
    if Appointment.objects.filter(
        patient_id=patient_id, practitioner_id=slot.practitioner_id,
        appointment_date=day, status__in=Appointment.ACTIVE,
    ).exists():
        raise BookingError("Patient already has an appointment with this doctor on this day.")
    
    # One place per patient, per doctor, per day also counts walk-in tickets (asked
    # through the queue module's selector, not its table, per ADR-001).
    from apps.queue.selectors import has_active_walk_in_ticket
    if has_active_walk_in_ticket(patient_id, slot.practitioner_id, day):
            raise BookingError("Patient already has a walk-in ticket with this doctor on this day.")

        # 3. Save. The database rules are the final guard.
    try:
        with transaction.atomic():
            online = channel == "online"
            return Appointment.objects.create(
                patient=patient, slot=slot, practitioner=slot.practitioner,
                appointment_date=day, channel=channel,
                status=Appointment.Status.HELD if online else Appointment.Status.BOOKED,
                hold_expires_at=timezone.now() + dt.timedelta(minutes=HOLD_MINUTES) if online else None,
            )
    except IntegrityError:
        raise BookingError("This slot was just booked by someone else.")

def confirm(appointment_id):
    """Held → booked (after online payment). Fails if the 10 minutes are over."""
    with transaction.atomic():
        appt = Appointment.objects.select_for_update().get(pk=appointment_id)
        if appt.status != "held":
            raise BookingError(f"Cannot confirm an appointment that is '{appt.status}'.")
        expired = appt.hold_expires_at <= timezone.now()
        appt.status = Appointment.Status.EXPIRED if expired else Appointment.Status.BOOKED
        if not expired:
            appt.hold_expires_at = None      # paid: there is no deadline any more
        appt.save()
    # Raised after saving, so the 'expired' status is kept
    if expired:
        raise BookingError("The 10-minute hold has expired. Please book again.")
    return appt


def expire_holds():
    """Expire every hold older than 10 minutes. Run every minute."""
    return _expire_stale_holds()


@transaction.atomic
def cancel(appointment_id, reason):
    appt = Appointment.objects.select_for_update().get(pk=appointment_id)
    if appt.status not in ("held", "booked"):
        raise BookingError(f"Cannot cancel an appointment that is '{appt.status}'.")
    appt.status = Appointment.Status.CANCELLED
    appt.cancelled_at = timezone.now()
    appt.cancel_reason = reason
    appt.save()
    return appt


@transaction.atomic
def check_in(appointment_id):
    appt = Appointment.objects.select_for_update().get(pk=appointment_id)
    if appt.status != "booked":
        raise BookingError(f"Cannot check in an appointment that is '{appt.status}'.")
    appt.status = Appointment.Status.CHECKED_IN
    appt.checked_in_at = timezone.now()
    appt.save()
    return appt


@transaction.atomic
def start_consultation(appointment_id):
    """Doctor calls the patient in: checked in -> in consultation."""
    appt = Appointment.objects.select_for_update().get(pk=appointment_id)
    if appt.status != "checked_in":
        raise BookingError(f"Cannot start a consultation for an appointment that is '{appt.status}'.")
    appt.status = Appointment.Status.IN_CONSULTATION
    appt.save()
    return appt


@transaction.atomic
def complete(appointment_id):
    """Doctor has finished: in consultation -> completed."""
    appt = Appointment.objects.select_for_update().get(pk=appointment_id)
    if appt.status != "in_consultation":
        raise BookingError(f"Cannot complete an appointment that is '{appt.status}'.")
    appt.status = Appointment.Status.COMPLETED
    appt.save()
    return appt

def free_slots(practitioner_id, day, facility_id=None, days=1):
    """Slots that can still be booked for one doctor from one day (Nepal date)
    for `days` days (default: just that day): not blocked, not already started,
    and not taken by a booked, checked-in or still-running held appointment.
    An expired hold counts as free."""
    tz = timezone.get_current_timezone()
    day_start = dt.datetime.combine(day, dt.time.min, tzinfo=tz)
    now = timezone.now()
    taken = Appointment.objects.filter(
        status__in=["booked", "checked_in", "in_consultation"]
    ).values("slot_id")
    live_holds = Appointment.objects.filter(status="held", hold_expires_at__gt=now).values("slot_id")
    slots = Slot.objects.filter(
            practitioner_id=practitioner_id,
            start_at__gte=max(day_start, now),
            start_at__lt=day_start + dt.timedelta(days=days),
            is_blocked=False,
        )
    if facility_id is not None:
        slots = slots.filter(facility_id=facility_id)
    return (
        slots
        .exclude(pk__in=taken)
        .exclude(pk__in=live_holds)
        .order_by("start_at")
    )


def _no_show_cutoff():
    """Slots that started before this moment are late enough to be marked no-show."""
    return timezone.now() - dt.timedelta(minutes=NO_SHOW_GRACE_MINUTES)


@transaction.atomic
def mark_no_show(appointment_id):
    """Booked, but the patient never came. Allowed only 30 minutes after the slot starts."""
    appt = Appointment.objects.select_for_update().select_related("slot").get(pk=appointment_id)
    if appt.status != "booked":
        raise BookingError(f"Cannot mark no-show for an appointment that is '{appt.status}'.")
    if appt.slot.start_at > _no_show_cutoff():
        raise BookingError(
            f"Too early: a no-show can be marked {NO_SHOW_GRACE_MINUTES} minutes after the slot starts."
        )
    appt.status = Appointment.Status.NO_SHOW
    appt.save()
    return appt


def mark_no_shows():
    """Mark every booked appointment whose slot started more than 30 minutes ago. Run nightly."""
    return Appointment.objects.filter(
        status=Appointment.Status.BOOKED, slot__start_at__lte=_no_show_cutoff()
    ).update(status=Appointment.Status.NO_SHOW)


@transaction.atomic
def reschedule(appointment_id, new_slot_id, facility_id=None):
    """Move a booked appointment to another slot in one step.

    The old appointment becomes 'rescheduled' (kept as history, its slot is
    free again) and a new 'booked' appointment is made for the new slot.
    Everything runs in one transaction: if the new slot can't be booked,
    nothing changes and the patient keeps the old slot.
    """
    old = Appointment.objects.select_for_update().get(pk=appointment_id)
    if facility_id is not None and old.slot.facility_id != facility_id:
        raise BookingError("Appointment is outside the selected facility.")
    if old.patient.is_restricted or old.patient.status == Patient.Status.MERGED:
        raise BookingError("Restricted patient access is not configured.")
    if old.status != "booked":
        raise BookingError(f"Cannot reschedule an appointment that is '{old.status}'.")
    if old.slot_id == new_slot_id:
        raise BookingError("The appointment is already in this slot.")

    old.status = Appointment.Status.RESCHEDULED
    old.save()                                   # frees the old slot and the 'one per day' rule

    new = book(old.patient_id, new_slot_id, channel=old.channel, facility_id=facility_id)
    if new.status == "held":                     # online booking already paid: no new hold
        new.status = Appointment.Status.BOOKED
        new.hold_expires_at = None
    new.rescheduled_from = old
    new.save()
    return new