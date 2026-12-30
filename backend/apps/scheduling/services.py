import datetime as dt
from zoneinfo import ZoneInfo

from django.core.exceptions import ValidationError
from django.conf import settings
from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.emr import services as emr
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.identity.selectors import active_role_assignments
from apps.patients.models import Patient

from .models import Appointment, DoctorSchedule, Slot, session_end_for_slot
from .scope import validate_scope
from .selectors import available_slots, eligible_slots, visit_conflict

def audit_appointment(appt, scope, action, previous=None, source=None, extra=None):
    from apps.core.audit import record_security_event
    record_security_event(request=scope.request if scope else None, actor=scope.actor if scope else None,
        facility=appt.slot.facility, action="appointment." + action, result="success",
        resource_type="appointment", resource_id=appt.pk,
        metadata={"from": previous, "to": appt.status, "department_id": appt.slot.department_id,
                  "source": source or ("portal" if scope and scope.permission == "patient" else "staff"), **(extra or {})})


HOLD_MINUTES = 10   #  online pre-payment holds the slot for 10 minutes

def _expire_stale_holds(**filters):
    """Turn holds whose 10 minutes are over into 'expired'. Returns how many."""
    count = 0
    for appt in Appointment.objects.select_for_update().filter(
        status=Appointment.Status.HELD, hold_expires_at__lte=timezone.now(), **filters
    ):
        appt.status = Appointment.Status.EXPIRED
        appt.save(update_fields=["status", "updated_at"])
        audit_appointment(appt, None, "expired", "held", "booking")
        count += 1
    return count

def weekday_of(day):
    """Return the weekday of a date as an integer, where Sunday is 0 and Saturday is 6."""
    return (day.weekday() + 1) % 7


@transaction.atomic
def generate_slots(from_date, to_date, *, facility_id=None, department_id=None,
                   practitioner_id=None, schedule_id=None, future_only=False):
    """Create slots from active schedules for each day from from_date to to_date.
    Exact existing slots are reused; conflicting slots abort the whole generation."""
    if from_date > to_date:
        raise ValidationError("Slot generation start date must be on or before its end date.")
    if (to_date - from_date).days > 60:
        raise ValidationError("Generate at most 61 calendar days at a time.")
    if any(value is not None for value in (department_id, practitioner_id, schedule_id)) and facility_id is None:
        raise ValidationError("Scoped generation requires a facility.")

    tz = timezone.get_current_timezone()          # Asia/Kathmandu from settings
    created = 0

    schedules = DoctorSchedule.objects.filter(is_active=True).select_related(
        "facility", "department", "practitioner__staff"
    ).filter(valid_from__lte=to_date).filter(
        Q(valid_to__isnull=True) | Q(valid_to__gte=from_date)
    ).order_by("practitioner_id", "weekday", "start_time", "pk")
    if facility_id is not None:
        schedules = schedules.filter(facility_id=facility_id)
    if department_id is not None:
        schedules = schedules.filter(department_id=department_id)
    if practitioner_id is not None:
        schedules = schedules.filter(practitioner_id=practitioner_id)
    if schedule_id is not None:
        schedules = schedules.filter(pk=schedule_id)
    # All generators and schedule creation serialize on the practitioner row.
    ids = list(schedules.order_by().values_list("practitioner_id", flat=True).distinct())
    list(PractitionerProfile.objects.select_for_update().filter(pk__in=ids).order_by("pk"))
    for schedule in schedules:
        validate_schedule_scope(schedule)
        staff = schedule.practitioner.staff
        eligible = (schedule.facility.is_active and schedule.department.is_active
            and staff.status == StaffProfile.Status.ACTIVE and staff.user_id
            and staff.user.is_active and active_role_assignments(staff.user).filter(
                facility_id=schedule.facility_id, group__name="Doctor"
            ).filter(Q(department__isnull=True) | Q(department_id=schedule.department_id)).exists())
        if not eligible:
            if schedule_id is not None:
                raise ValidationError("An active doctor assignment and clinical scope are required.")
            continue
        validate_no_overlapping_schedules(schedule, from_date, to_date)
        if schedule.is_walk_in:
            continue                                  # walk-in sessions give out tokens, not slots
        day = max(from_date, schedule.valid_from)
        last = min(to_date, schedule.valid_to or to_date, schedule.practitioner.valid_until or to_date)

        while day <= last:
            if weekday_of(day) == schedule.weekday:
                start = dt.datetime.combine(day, schedule.start_time, tzinfo=tz)
                session_end = dt.datetime.combine(day, schedule.end_time, tzinfo=tz)
                step = dt.timedelta(minutes=schedule.slot_minutes)

                while start + step <= session_end:
                    expected_end = start + step
                    if future_only and start <= timezone.now():
                        start += step
                        continue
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


def _weekday_occurs_between(start, end, weekday):
    """Return whether weekday (Sunday=0) occurs in the inclusive date range."""
    offset = (weekday - weekday_of(start)) % 7
    return (end - start).days >= offset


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


def slot_matches_schedule(slot):
    """Check the local grid without changing a manual block or historical slot."""
    schedule = slot.schedule
    tz = ZoneInfo("Asia/Kathmandu")
    start = timezone.localtime(slot.start_at, tz)
    end = timezone.localtime(slot.end_at, tz)
    day = start.date()
    opening = dt.datetime.combine(day, schedule.start_time, tzinfo=tz)
    closing = dt.datetime.combine(day, schedule.end_time, tzinfo=tz)
    step = dt.timedelta(minutes=schedule.slot_minutes)
    return (schedule.valid_from <= day and (not schedule.valid_to or day <= schedule.valid_to)
        and (not schedule.practitioner.valid_until or day <= schedule.practitioner.valid_until)
        and weekday_of(day) == schedule.weekday and opening <= start and end <= closing
        and end - start == step and (start - opening) % step == dt.timedelta(0)
        and RoleAssignment.objects.filter(user_id=schedule.practitioner.staff.user_id,
            facility_id=schedule.facility_id, group__name="Doctor", revoked_at__isnull=True,
            valid_from__lte=day).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=day))
            .filter(Q(department__isnull=True) | Q(department_id=schedule.department_id)).exists())


class BookingError(Exception):
    """The booking was refused. The message is safe to show staff."""


def _lock_practitioner(practitioner_id):
    PractitionerProfile.objects.select_for_update().get(pk=practitioner_id)


def _share_lock(model, pk):
    """PostgreSQL shared row locks permit parallel bookings by other doctors."""
    if pk is None:
        return
    table = connection.ops.quote_name(model._meta.db_table)
    column = connection.ops.quote_name(model._meta.pk.column)
    with connection.cursor() as cursor:
        cursor.execute(f"SELECT {column} FROM {table} WHERE {column} = %s FOR SHARE", [pk])


def _lock_slot_eligibility(slot):
    from django.contrib.auth import get_user_model
    from apps.core.models import Department, Facility
    DoctorSchedule.objects.select_for_update().get(pk=slot.schedule_id)
    _share_lock(Facility, slot.facility_id)
    _share_lock(Department, slot.department_id)
    _share_lock(StaffProfile, slot.practitioner.staff_id)
    staff = StaffProfile.objects.get(pk=slot.practitioner.staff_id)
    _share_lock(get_user_model(), staff.user_id)
    list(RoleAssignment.objects.select_for_update(of=("self",)).filter(
        user_id=staff.user_id, facility_id=slot.facility_id,
        group__name="Doctor").order_by("pk"))


def _lock_appointment(appointment_id):
    practitioner_id = Appointment.objects.filter(pk=appointment_id).values_list("practitioner_id", flat=True).first()
    if practitioner_id is None:
        raise BookingError("Appointment not found.")
    _lock_practitioner(practitioner_id)
    return Appointment.objects.select_for_update().get(pk=appointment_id)


def _authorize_appointment(scope, appt):
    validate_scope(scope, facility_id=appt.slot.facility_id, department_id=appt.slot.department_id,
                   practitioner_id=appt.practitioner_id, patient_id=appt.patient_id)
    if not Patient.objects.filter(pk=appt.patient_id, registered_facility_id=appt.slot.facility_id,
        is_restricted=False).exclude(status=Patient.Status.MERGED).exists():
        raise BookingError("Patient not found.")


def _portal_mutation_gate(scope, *modules):
    if scope and scope.permission == "patient":
        from apps.portal.access import portal_facility
        facility = portal_facility(*modules, lock=True)
        if facility.pk != scope.facility_id:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Appointment is outside your authorized facility.")


def _lock_portal_account(scope):
    """Serialize patient mutations with consent and account ownership changes."""
    if not scope or scope.permission != "patient":
        return
    from django.contrib.auth import get_user_model
    from rest_framework.exceptions import PermissionDenied
    from apps.portal.models import PatientAccount
    account = PatientAccount.objects.select_for_update().filter(
        user=scope.actor, patient_id=scope.patient_id
    ).first()
    if account is None:
        raise PermissionDenied("Scheduling authorization is no longer valid.")
    _share_lock(get_user_model(), account.user_id)


def demo_confirmation_enabled():
    return bool(settings.HMS_ENVIRONMENT in ("development", "test") and settings.DEBUG
                and settings.PORTAL_DEMO_CONFIRMATION_ENABLED and settings.PAYMENT_MODE == "demo")


@transaction.atomic
def book(patient_id, slot_id, channel="counter", *, scope, audit=True):
    _portal_mutation_gate(scope, "appointments")
    if scope and scope.permission == "patient" and not demo_confirmation_enabled():
        from apps.portal.access import PortalBookingUnavailable
        raise PortalBookingUnavailable()
    _lock_portal_account(scope)
    # 1. Time lock: lock this slot row. A second person booking it at the same moment waits here.
    practitioner_id = Slot.objects.filter(pk=slot_id).values_list("practitioner_id", flat=True).first()
    if practitioner_id is None:
        raise BookingError("Slot not found.")
    _lock_practitioner(practitioner_id)
    slot = Slot.objects.select_for_update(of=("self",)).select_related("schedule", "practitioner__staff", "department").filter(pk=slot_id).first()
    if slot is None:
        raise BookingError("Slot not found.")
    validate_scope(scope, facility_id=slot.facility_id, department_id=slot.department_id,
                   practitioner_id=slot.practitioner_id, patient_id=patient_id)
    if scope.permission == "patient" and channel != Appointment.Channel.ONLINE:
        raise BookingError("Patient bookings must use the online channel.")
    if scope.permission != "patient" and channel not in (Appointment.Channel.COUNTER, Appointment.Channel.PHONE, Appointment.Channel.WALK_IN):
        raise BookingError("Staff bookings must use a desk channel.")
    # Lock eligibility records while rechecking so concurrent deactivation or
    # schedule edits cannot race the booking.
    _lock_slot_eligibility(slot)
    slot.refresh_from_db()
    if not eligible_slots().filter(pk=slot.pk).exists():
        raise BookingError("This practitioner or slot is no longer available.")
    if slot.is_blocked:
        raise BookingError("This slot is blocked (doctor unavailable).")
    if slot.start_at <= timezone.now():
        raise BookingError("This slot has already started.")
    try:
        validate_slot_scope(slot)
    except ValidationError as error:
        raise BookingError("This slot has inconsistent facility, department, or practitioner data.") from error
    try:
        patient = Patient.objects.select_for_update().get(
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
    if patient.status != Patient.Status.ACTIVE:
        raise BookingError("Patient not found.")

    day = timezone.localtime(slot.start_at).date()

    # An old hold whose 10 minutes are over shouldn't block anyone
    _expire_stale_holds(slot=slot)
    _expire_stale_holds(patient_id=patient_id, practitioner_id=slot.practitioner_id, appointment_date=day)

    # 2. Clear messages for staff
    if Appointment.objects.filter(slot=slot, status__in=Appointment.ACTIVE).exists():
        raise BookingError("This slot is already booked.")
    conflict = visit_conflict(patient_id, slot.practitioner_id, day)
    if conflict == "appointment":
        raise BookingError("Patient already has an appointment with this doctor on this day.")
    # One place per patient, per doctor, per day also counts walk-in tickets (asked
    # through the queue module's selector, not its table, per ADR-001).
    from apps.queue.selectors import has_active_walk_in_ticket
    if has_active_walk_in_ticket(patient_id, slot.practitioner_id, day):
        raise BookingError("Patient already has a walk-in ticket with this doctor on this day.")

    # The database constraints are the final guard.
    try:
        with transaction.atomic():
            online = channel == "online"
            appt = Appointment.objects.create(
                patient=patient, slot=slot, practitioner=slot.practitioner,
                appointment_date=day, channel=channel,
                status=Appointment.Status.HELD if online else Appointment.Status.BOOKED,
                hold_expires_at=timezone.now() + dt.timedelta(minutes=HOLD_MINUTES) if online else None,
                session_ends_at=session_end_for_slot(slot),
            )
            if audit:
                audit_appointment(appt, scope, "reserved" if online else "booked")
            return appt
    except (IntegrityError, ValidationError):
        raise BookingError("This slot was just booked by someone else.")

def confirm(appointment_id, *, scope=None, demo=False):
    """Held → booked (after online payment). Fails if the 10 minutes are over."""
    with transaction.atomic():
        _portal_mutation_gate(scope, "appointments")
        appt = _lock_appointment(appointment_id)
        _authorize_appointment(scope, appt)
        if (not demo or scope.permission != "patient" or appt.channel != Appointment.Channel.ONLINE
                or not demo_confirmation_enabled()):
            raise BookingError("Payment confirmation is unavailable.")
        if appt.status != "held":
            raise BookingError(f"Cannot confirm an appointment that is '{appt.status}'.")
        expired = appt.hold_expires_at <= timezone.now()
        if not expired:
            _lock_slot_eligibility(appt.slot)
            patient = Patient.objects.select_for_update().get(pk=appt.patient_id)
            if patient.is_restricted or patient.status != Patient.Status.ACTIVE:
                raise BookingError("Patient unavailable.")
            expired = appt.hold_expires_at <= timezone.now()
            if not expired and (not eligible_slots(future_only=False).filter(pk=appt.slot_id).exists()
                    or appt.slot.start_at <= timezone.now()):
                raise BookingError("This slot is no longer available for confirmation.")
            if not expired and visit_conflict(appt.patient_id, appt.practitioner_id,
                    appt.appointment_date, exclude_appointment_id=appt.pk):
                raise BookingError("This visit conflicts with another active visit.")
        appt.status = Appointment.Status.EXPIRED if expired else Appointment.Status.BOOKED
        if not expired:
            appt.hold_expires_at = None      # paid: there is no deadline any more
        appt.save()
        audit_appointment(appt, scope, "expired" if expired else "demo_confirmed", "held", "demo")
    # Raised after saving, so the 'expired' status is kept
    if expired:
        raise BookingError("The 10-minute hold has expired. Please book again.")
    return appt


def expire_holds():
    """Expire holds under the same locks used by booking and confirmation."""
    count = 0
    ids = list(Appointment.objects.filter(status=Appointment.Status.HELD,
        hold_expires_at__lte=timezone.now()).order_by("practitioner_id", "pk").values_list("pk", flat=True))
    for pk in ids:
        with transaction.atomic():
            appt = _lock_appointment(pk)
            if appt.status != Appointment.Status.HELD or appt.hold_expires_at > timezone.now():
                continue
            appt.status = Appointment.Status.EXPIRED
            appt.save(update_fields=["status", "updated_at"])
            audit_appointment(appt, None, "expired", "held", "scheduled")
            count += 1
    return count


@transaction.atomic
def cancel(appointment_id, reason, *, scope):
    _portal_mutation_gate(scope)
    _lock_portal_account(scope)
    appt = _lock_appointment(appointment_id)
    _authorize_appointment(scope, appt)
    if appt.status not in ("held", "booked"):
        raise BookingError(f"Cannot cancel an appointment that is '{appt.status}'.")
    previous = appt.status
    appt.status = Appointment.Status.CANCELLED
    appt.cancelled_at = timezone.now()
    appt.cancel_reason = reason
    appt.save()
    audit_appointment(appt, scope, "cancel", previous)
    return appt

def _emr(action, appt):
    """Tell EMR about this visit (open, start or complete its encounter) in the same
    transaction. EMR gets plain values from our row; it never reads our tables (ADR-001)."""
    visit = emr.Visit(
        facility_id=appt.slot.facility_id, department_id=appt.slot.department_id,
        patient_id=appt.patient_id, practitioner_id=appt.practitioner_id, appointment_id=appt.pk,
        fee_collected=appt.channel == Appointment.Channel.ONLINE,  # paid (or demo-confirmed) when booked in the portal
    )
    try:
        return action(visit)
    except emr.EncounterError as problem:
        raise BookingError(str(problem)) from problem


def check_in_window_open(appt, now=None):
    now = now or timezone.now()
    nepal = ZoneInfo("Asia/Kathmandu")
    return (appt.status == Appointment.Status.BOOKED
            and timezone.localtime(now, nepal).date() == appt.appointment_date
            and now <= appt.session_ends_at + dt.timedelta(minutes=settings.NO_SHOW_GRACE_MINUTES))


@transaction.atomic
def check_in(appointment_id, *, scope):
    appt = _lock_appointment(appointment_id)
    _authorize_appointment(scope, appt)
    if appt.status != "booked":
        raise BookingError(f"Cannot check in an appointment that is '{appt.status}'.")
    nepal = ZoneInfo("Asia/Kathmandu")
    if not check_in_window_open(appt):
        raise BookingError("Check-in is available only on the appointment date until the session deadline.")
    try:
        validate_slot_scope(appt.slot)
    except ValidationError as exc:
        raise BookingError("Appointment schedule is inconsistent.") from exc
    if appt.practitioner_id != appt.slot.practitioner_id or appt.appointment_date != timezone.localtime(appt.slot.start_at, nepal).date() or appt.session_ends_at < appt.slot.end_at:
        raise BookingError("Appointment schedule is inconsistent.")
    _lock_slot_eligibility(appt.slot)
    patient = Patient.objects.select_for_update().get(pk=appt.patient_id)
    if patient.is_restricted or patient.status != Patient.Status.ACTIVE or not eligible_slots(
        future_only=False).filter(pk=appt.slot_id).exists():
        raise BookingError("This appointment is not eligible for check-in.")
    appt.status = Appointment.Status.CHECKED_IN
    appt.checked_in_at = timezone.now()
    appt.save()
    audit_appointment(appt, scope, "check_in", "booked")
    _emr(emr.open_encounter, appt)              # arrival opens the visit folder (OPD/EMR plan, decision 2)
    return appt


@transaction.atomic
def start_consultation(appointment_id, *, scope):
    """Doctor calls the patient in: checked in -> in consultation."""
    appt = _lock_appointment(appointment_id)
    _authorize_appointment(scope, appt)
    if scope.practitioner_id != appt.practitioner_id:
        raise BookingError("An assigned practitioner is required.")
    if appt.status != "checked_in":
        raise BookingError(f"Cannot start a consultation for an appointment that is '{appt.status}'.")
    appt.status = Appointment.Status.IN_CONSULTATION
    appt.save()
    audit_appointment(appt, scope, "consultation_started", "checked_in")
    _emr(emr.start_consultation, appt)
    return appt


@transaction.atomic
def complete(appointment_id, *, scope):
    """Doctor has finished: in consultation -> completed."""
    appt = _lock_appointment(appointment_id)
    _authorize_appointment(scope, appt)
    if scope.practitioner_id != appt.practitioner_id:
        raise BookingError("An assigned practitioner is required.")
    if appt.status != "in_consultation":
        raise BookingError(f"Cannot complete an appointment that is '{appt.status}'.")
    appt.status = Appointment.Status.COMPLETED
    appt.save()
    audit_appointment(appt, scope, "complete", "in_consultation")
    _emr(emr.complete, appt)
    return appt

def free_slots_range(practitioner_id, start_date, days=1, facility_id=None):
    """Free slots for one doctor over a range of Nepal calendar dates.

    not blocked, not already started, and not taken by a booked, checked-in
    or still-running held appointment. An expired hold counts as free."""
    tz = timezone.get_current_timezone()
    range_start = dt.datetime.combine(start_date, dt.time.min, tzinfo=tz)
    range_end = range_start + dt.timedelta(days=days)
    now = timezone.now()
    slots = available_slots().filter(
            practitioner_id=practitioner_id,
            start_at__gte=max(range_start, now),
            start_at__lt=range_end,
            is_blocked=False,
        )
    if facility_id is not None:
        slots = slots.filter(facility_id=facility_id)
    return slots.order_by("start_at")


def free_slots(practitioner_id, day, facility_id=None):
    """Free slots for one doctor on one Nepal calendar date."""
    return free_slots_range(practitioner_id, day, days=1, facility_id=facility_id)


def no_show_cutoff(now=None):
    return (now or timezone.now()) - dt.timedelta(minutes=settings.NO_SHOW_GRACE_MINUTES)


def can_mark_no_show(appt, now=None):
    return appt.status == Appointment.Status.BOOKED and appt.session_ends_at <= no_show_cutoff(now)


@transaction.atomic
def mark_no_show(appointment_id, *, scope):
    """Only booked appointments past their snapshotted session deadline qualify."""
    appt = _lock_appointment(appointment_id)
    _authorize_appointment(scope, appt)
    if appt.status != "booked":
        raise BookingError(f"Cannot mark no-show for an appointment that is '{appt.status}'.")
    if not can_mark_no_show(appt):
        raise BookingError(
            f"Too early: wait {settings.NO_SHOW_GRACE_MINUTES} minutes after the session ends."
        )
    appt.status = Appointment.Status.NO_SHOW
    appt.save()
    audit_appointment(appt, scope, "no_show", "booked")
    return appt


def mark_no_shows():
    """Repeat-safe processing using the same deadline as the manual action."""
    count = 0
    ids = Appointment.objects.filter(status=Appointment.Status.BOOKED,
        session_ends_at__lte=no_show_cutoff()).order_by("practitioner_id", "pk").values_list("pk", flat=True)
    for pk in list(ids):
        with transaction.atomic():
            appt = _lock_appointment(pk)
            if not can_mark_no_show(appt):
                continue
            appt.status = Appointment.Status.NO_SHOW
            appt.save(update_fields=["status", "updated_at"])
            audit_appointment(appt, None, "no_show", "booked", "scheduled")
            count += 1
    return count


@transaction.atomic
def reschedule(appointment_id, new_slot_id, *, scope):
    """Move a booked appointment to another slot in one step.

    The old appointment becomes 'rescheduled' (kept as history, its slot is
    free again) and a new 'booked' appointment is made for the new slot.
    Everything runs in one transaction: if the new slot can't be booked,
    nothing changes and the patient keeps the old slot.
    """
    _portal_mutation_gate(scope, "appointments")
    old = _lock_appointment(appointment_id)
    _authorize_appointment(scope, old)
    destination = Slot.objects.filter(pk=new_slot_id).first()
    if not destination:
        raise BookingError("Slot not found.")
    _authorize_appointment(scope, type("Destination", (), {
        "slot": destination, "practitioner_id": destination.practitioner_id, "patient_id": old.patient_id
    })())
    # Cross-practitioner and cross-department moves require a separate policy.
    if (destination.practitioner_id, destination.department_id) != (old.practitioner_id, old.slot.department_id):
        raise BookingError("Rescheduling must remain with the same practitioner and department.")
    if old.patient.is_restricted or old.patient.status == Patient.Status.MERGED:
        raise BookingError("Restricted patient access is not configured.")
    if old.status != "booked":
        raise BookingError(f"Cannot reschedule an appointment that is '{old.status}'.")
    if old.slot_id == new_slot_id:
        raise BookingError("The appointment is already in this slot.")

    old.status = Appointment.Status.RESCHEDULED
    old.save()                                   # frees the old slot and the 'one per day' rule

    # A confirmed online appointment is moved without creating a new payment.
    booking_channel = old.channel
    if booking_channel == Appointment.Channel.ONLINE:
        booking_channel = Appointment.Channel.COUNTER
    new = book(old.patient_id, new_slot_id, channel=booking_channel, scope=scope, audit=False)
    new.channel = old.channel
    if new.status == "held":                     # online booking already paid: no new hold
        new.status = Appointment.Status.BOOKED
        new.hold_expires_at = None
    new.rescheduled_from = old
    new.save()
    audit_appointment(old, scope, "rescheduled", "booked",
                      extra={"replacement_appointment_id": str(new.pk), "replacement_status": new.status})
    return new
