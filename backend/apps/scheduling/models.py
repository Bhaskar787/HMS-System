import datetime as dt
from zoneinfo import ZoneInfo

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import TimeStampedModel


class Weekday(models.IntegerChoices):
    SUNDAY = 0, "Sunday"
    MONDAY = 1, "Monday"
    TUESDAY = 2, "Tuesday"
    WEDNESDAY = 3, "Wednesday"
    THURSDAY = 4, "Thursday"
    FRIDAY = 5, "Friday"
    SATURDAY = 6, "Saturday"


class DoctorSchedule(TimeStampedModel):
    class SessionType(models.TextChoices):
        # Two kinds of shift that never overlap for one doctor:
        APPOINTMENT = "appointment", "Appointment (timed slots for online and desk bookings)"
        WALK_IN = "walk_in", "Walk-in (token queue, no booked times)"

    facility = models.ForeignKey(
        "core.Facility", on_delete=models.PROTECT, related_name="doctor_schedules"
    )
    department = models.ForeignKey(
        "core.Department", on_delete=models.PROTECT, related_name="doctor_schedules"
    )
    practitioner = models.ForeignKey(
        "identity.PractitionerProfile", on_delete=models.PROTECT, related_name="doctor_schedules"
    )

    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    slot_minutes = models.PositiveSmallIntegerField(default=10)
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    session_type = models.CharField(
        max_length=12, choices=SessionType.choices, default=SessionType.APPOINTMENT,
        help_text="Appointment sessions get timed slots; walk-in sessions give out tokens.",
    )
    room = models.CharField(max_length=40, blank=True, help_text="Where the doctor sits, e.g. Room 3")
    walk_in_cutoff_minutes = models.PositiveSmallIntegerField(
        default=30,
        help_text="Walk-in sessions only: no new tickets this many minutes before the session ends.",
    )

    class Meta:
        ordering = ["practitioner_id", "weekday", "start_time"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_time__gt=F("start_time")),
                name="schedule_end_after_start",
                violation_error_message="End time must be after start time.",
            ),
            models.CheckConstraint(
                condition=Q(slot_minutes__gt=0),
                name="schedule_slot_minutes_positive",
                violation_error_message="Slot length must be more than 0 minutes.",
            ),
            models.CheckConstraint(
                condition=Q(valid_to__isnull=True) | Q(valid_to__gte=F("valid_from")),
                name="schedule_valid_to_after_from",
                violation_error_message="'Valid to' date must be on or after 'Valid from'.",
            ),
        ]

    def clean(self):
        super().clean()
        if self.department_id and self.facility_id:
            if self.department.facility_id != self.facility_id:
                raise ValidationError({"department": "Department must belong to the schedule facility."})
        if self.practitioner_id and self.facility_id:
            staff = self.practitioner.staff
            if staff.facility_id != self.facility_id:
                raise ValidationError({"practitioner": "Practitioner's staff facility must match the schedule facility."})
            if staff.department_id and staff.department_id != self.department_id:
                raise ValidationError({"practitioner": "Practitioner's staff department must match the schedule department."})
        if self.is_walk_in and self.start_time and self.end_time and self.slot_minutes and self.walk_in_capacity < 1:
            raise ValidationError({
                "walk_in_cutoff_minutes": "No walk-in ticket would fit: the session length minus the cut-off "
                "must be at least one appointment length.",
            })

    @property
    def is_walk_in(self):
        return self.session_type == self.SessionType.WALK_IN

    @property
    def session_minutes(self):
        """Length of the session in minutes, e.g. 11:00 to 13:00 = 120."""
        start = self.start_time.hour * 60 + self.start_time.minute
        end = self.end_time.hour * 60 + self.end_time.minute
        return end - start

    @property
    def walk_in_capacity(self):
        """How many walk-in tickets one session can take:
        (session length - cut-off) / minutes per patient. 0 for appointment sessions."""
        if not self.is_walk_in:
            return 0
        return max(0, (self.session_minutes - self.walk_in_cutoff_minutes) // self.slot_minutes)

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Doctor #{self.practitioner_id} {self.get_weekday_display()} {self.start_time:%H:%M}-{self.end_time:%H:%M}"


class Slot(TimeStampedModel):
    schedule = models.ForeignKey(DoctorSchedule, on_delete=models.PROTECT, related_name="slots")
    facility = models.ForeignKey(
        "core.Facility", on_delete=models.PROTECT, related_name="schedule_slots"
    )
    department = models.ForeignKey(
        "core.Department", on_delete=models.PROTECT, related_name="schedule_slots"
    )
    practitioner = models.ForeignKey(
        "identity.PractitionerProfile", on_delete=models.PROTECT, related_name="schedule_slots"
    )
    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    is_blocked = models.BooleanField(default=False, help_text="Doctor on leave or session cancelled")

    class Meta:
        ordering = ["start_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["practitioner", "start_at"],
                name="one_slot_per_doctor_per_time",
                violation_error_message="This doctor already has a slot at this time.",
            ),
            models.CheckConstraint(
                condition=Q(end_at__gt=F("start_at")),
                name="slot_end_after_start",
                violation_error_message="Slot must end after it starts.",
            ),
        ]

    def clean(self):
        super().clean()
        if self.department_id and self.facility_id:
            if self.department.facility_id != self.facility_id:
                raise ValidationError({"department": "Department must belong to the slot facility."})
        if self.schedule_id:
            expected = {
                "facility_id": self.schedule.facility_id,
                "department_id": self.schedule.department_id,
                "practitioner_id": self.schedule.practitioner_id,
            }
            mismatches = {
                field.removesuffix("_id"): "Must match the associated doctor schedule."
                for field, value in expected.items()
                if getattr(self, field) != value
            }
            if mismatches:
                raise ValidationError(mismatches)
        if self.practitioner_id and self.facility_id:
            staff = self.practitioner.staff
            if staff.facility_id != self.facility_id:
                raise ValidationError({"practitioner": "Practitioner's staff facility must match the slot facility."})
            if staff.department_id and staff.department_id != self.department_id:
                raise ValidationError({"practitioner": "Practitioner's staff department must match the slot department."})

    def save(self, *args, **kwargs):
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Doctor #{self.practitioner_id} {timezone.localtime(self.start_at):%Y-%m-%d %H:%M}"


def session_end_for_slot(slot):
    """Resolve the session's end on the slot's Nepal calendar date."""
    nepal = ZoneInfo("Asia/Kathmandu")
    day = timezone.localtime(slot.start_at, nepal).date()
    return dt.datetime.combine(day, slot.schedule.end_time, tzinfo=nepal)


class Appointment(TimeStampedModel):
    class Status(models.TextChoices):
        HELD = "held", "Held (online, awaiting payment)"
        BOOKED = "booked", "Booked"
        CHECKED_IN = "checked_in", "Checked in"
        IN_CONSULTATION = "in_consultation", "In consultation"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"
        NO_SHOW = "no_show", "No-show"
        EXPIRED = "expired", "Hold expired"
        RESCHEDULED = "rescheduled", "Rescheduled (moved to another slot)"

    class Channel(models.TextChoices):
        COUNTER = "counter", "Counter"
        PHONE = "phone", "Phone"
        ONLINE = "online", "Online"
        WALK_IN = "walk_in", "Walk-in"

    # These statuses occupy a seat (the slot, and the patient's one visit per doctor per day).
    ACTIVE = ["held", "booked", "checked_in", "in_consultation"]

    patient = models.ForeignKey(
        "patients.Patient", on_delete=models.PROTECT, related_name="appointments"
    )
    slot = models.ForeignKey(Slot, on_delete=models.PROTECT, related_name="appointments")
    practitioner = models.ForeignKey(
        "identity.PractitionerProfile", on_delete=models.PROTECT, related_name="appointments"
    )
    appointment_date = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.BOOKED)
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.COUNTER)
    hold_expires_at = models.DateTimeField(null=True, blank=True)
    session_ends_at = models.DateTimeField(editable=False)
    checked_in_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)
    rescheduled_from = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="rescheduled_to",
        help_text="The earlier appointment this one replaced",
    )

    class Meta:
        ordering = ["slot__start_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["slot"],
                condition=Q(status__in=["held", "booked", "checked_in", "in_consultation"]),
                name="one_active_appointment_per_slot",
                violation_error_message="This slot is already booked.",
            ),
            models.UniqueConstraint(
                fields=["patient", "practitioner", "appointment_date"],
                condition=Q(status__in=["held", "booked", "checked_in", "in_consultation"]),
                name="one_active_appointment_per_patient_doctor_day",
                violation_error_message="Patient already has an appointment with this doctor on this day.",
            ),
            models.CheckConstraint(
                condition=~Q(status="held") | Q(hold_expires_at__isnull=False),
                name="held_needs_expiry",
                violation_error_message="A held appointment must have an expiry time.",
            ),
        ]

    def clean(self):
        super().clean()
        if self.slot_id and self.practitioner_id:
            if self.slot.practitioner_id != self.practitioner_id:
                raise ValidationError({"practitioner": "Practitioner must match the slot."})
        if self.slot_id and self.appointment_date:
            slot_date = timezone.localtime(self.slot.start_at).date()
            if self.appointment_date != slot_date:
                raise ValidationError({"appointment_date": "Date must match the slot start date."})

    def save(self, *args, **kwargs):
        if not self.session_ends_at and self.slot_id:
            self.session_ends_at = session_end_for_slot(self.slot)
        self.full_clean()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"Patient #{self.patient_id} → {self.slot} ({self.status})"


class BookingRequest(models.Model):
    """Successful booking intents. Stored in the same transaction as the appointment."""
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT)
    audience = models.CharField(max_length=12)
    operation = models.CharField(max_length=24, default="book")
    key = models.UUIDField()
    fingerprint = models.CharField(max_length=64)
    appointment = models.ForeignKey(Appointment, on_delete=models.PROTECT)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        constraints = [models.UniqueConstraint(
            fields=["actor", "facility", "audience", "operation", "key"], name="unique_booking_intent")]
