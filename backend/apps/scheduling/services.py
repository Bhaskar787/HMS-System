import datetime as dt

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import Appointment, DoctorSchedule, Slot

NO_SHOW_GRACE_MINUTES = 30   # how long after the slot starts before "didn't come" can be recorded
HOLD_MINUTES = 10   #  online pre-payment holds the slot for 10 minutes

def _expire_stale_holds(**filters):
    """Turn holds whose 10 minutes are over into 'expired'. Returns how many."""
    return Appointment.objects.filter(
        status=Appointment.Status.HELD, hold_expires_at__lte=timezone.now(), **filters
    ).update(status=Appointment.Status.EXPIRED)

def weekday_of(day):
    """Return the weekday of a date as an integer, where Sunday is 0 and Saturday is 6."""
    return (day.weekday() + 1) % 7


def generate_slots(from_date, to_date):
    """Create slots from active schedules for each day from from_date to to_date.
    slots that already exist are skipped."""
    tz = timezone.get_current_timezone()          # Asia/Kathmandu from settings
    created = 0

    schedules = DoctorSchedule.objects.filter(is_active=True)
    for schedule in schedules:
        day = max(from_date, schedule.valid_from)
        last = min(to_date, schedule.valid_to or to_date)

        while day <= last:
            if weekday_of(day) == schedule.weekday:
                start = dt.datetime.combine(day, schedule.start_time, tzinfo=tz)
                session_end = dt.datetime.combine(day, schedule.end_time, tzinfo=tz)
                step = dt.timedelta(minutes=schedule.slot_minutes)

                while start + step <= session_end:
                    _, was_created = Slot.objects.get_or_create(
                        practitioner_id=schedule.practitioner_id,
                        start_at=start,
                        defaults={
                            "schedule": schedule,
                            "facility_id": schedule.facility_id,
                            "department_id": schedule.department_id,
                            "end_at": start + step,
                        },
                    )
                    created += was_created
                    start += step
            day += dt.timedelta(days=1)

    return created

class BookingError(Exception):
    """The booking was refused. The message is safe to show staff."""


@transaction.atomic
def book(patient_id, slot_id, channel="counter"):
    # 1. Time lock: lock this slot row. A second person booking it at the same moment waits here.
    slot = Slot.objects.select_for_update().filter(pk=slot_id).first()
    if slot is None:
        raise BookingError("Slot not found.")
    if slot.is_blocked:
        raise BookingError("This slot is blocked (doctor unavailable).")
    if slot.start_at <= timezone.now():
        raise BookingError("This slot has already started.")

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

        # 3. Save. The database rules are the final guard.
    try:
        with transaction.atomic():
            online = channel == "online"
            return Appointment.objects.create(
                patient_id=patient_id, slot=slot, practitioner_id=slot.practitioner_id,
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
        appt.save()
    # Raised after saving, so the 'expired' status is kept
    if expired:
        raise BookingError("The 10-minute hold has expired. Please book again.")
    return appt


def expire_holds():
    """Expire every hold older than 10 minutes. Run every minute (cron job later)."""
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
    """Doctor calls the patient in: checked_in -> in_consultation."""
    appt = Appointment.objects.select_for_update().get(pk=appointment_id)
    if appt.status != "checked_in":
        raise BookingError(f"Cannot start a consultation for an appointment that is '{appt.status}'.")
    appt.status = Appointment.Status.IN_CONSULTATION
    appt.save()
    return appt


@transaction.atomic
def complete(appointment_id):
    """Doctor finishes: in_consultation -> completed."""
    appt = Appointment.objects.select_for_update().get(pk=appointment_id)
    if appt.status != "in_consultation":
        raise BookingError(f"Cannot complete an appointment that is '{appt.status}'.")
    appt.status = Appointment.Status.COMPLETED
    appt.save()
    return appt


def free_slots(practitioner_id, day):
    """Slots that can still be booked for one doctor on one day (Nepal date):
    not blocked, not already started, and not taken by a booked, checked-in
    or still-running held appointment. An expired hold counts as free."""
    tz = timezone.get_current_timezone()
    day_start = dt.datetime.combine(day, dt.time.min, tzinfo=tz)
    now = timezone.now()
    taken = Appointment.objects.filter(status__in=["booked", "checked_in", "in_consultation"]).values("slot_id")    
    live_holds = Appointment.objects.filter(status="held", hold_expires_at__gt=now).values("slot_id")
    return (
        Slot.objects.filter(
            practitioner_id=practitioner_id,
            start_at__gte=max(day_start, now),
            start_at__lt=day_start + dt.timedelta(days=1),
            is_blocked=False,
        )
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
def reschedule(appointment_id, new_slot_id):
    """Move a booked appointment to another slot in one step.

    The old appointment becomes 'rescheduled' (kept as history, its slot is
    free again) and a new 'booked' appointment is made for the new slot.
    Everything runs in one transaction: if the new slot can't be booked,
    nothing changes and the patient keeps the old slot.
    """
    old = Appointment.objects.select_for_update().get(pk=appointment_id)
    if old.status != "booked":
        raise BookingError(f"Cannot reschedule an appointment that is '{old.status}'.")
    if old.slot_id == new_slot_id:
        raise BookingError("The appointment is already in this slot.")

    old.status = Appointment.Status.RESCHEDULED
    old.save()                                   # frees the old slot and the 'one per day' rule

    new = book(old.patient_id, new_slot_id, channel=old.channel)   # same checks as a normal booking
    if new.status == "held":                     # online booking already paid: no new hold
        new.status = Appointment.Status.BOOKED
        new.hold_expires_at = None
    new.rescheduled_from = old
    new.save()
    return new