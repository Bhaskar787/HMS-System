from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q
from django.utils import timezone


class Weekday(models.IntegerChoices):
    SUNDAY = 0, "Sunday"
    MONDAY = 1, "Monday"
    TUESDAY = 2, "Tuesday"
    WEDNESDAY = 3, "Wednesday"
    THURSDAY = 4, "Thursday"
    FRIDAY = 5, "Friday"
    SATURDAY = 6, "Saturday"


class DoctorSchedule(models.Model):
    # Who, where (stored as IDs:
    facility_id = models.BigIntegerField(db_index=True)
    department_id = models.BigIntegerField(db_index=True)
    practitioner_id = models.BigIntegerField(db_index=True)

    # When
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    slot_minutes = models.PositiveSmallIntegerField(default=10)

    # From which date this timetable applies
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    # Housekeeping
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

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
        """One doctor can't be in two sessions at once: same weekday, times
        that overlap, and valid dates that overlap. Runs in the admin form and
        whenever code calls full_clean()."""
        if not (self.start_time and self.end_time and self.valid_from) or self.weekday is None:
            return  # the field checks will report what's missing
        if not self.is_active:
            return  # a switched-off schedule can't clash
        clashes = DoctorSchedule.objects.filter(
            practitioner_id=self.practitioner_id,
            weekday=self.weekday,
            is_active=True,
            start_time__lt=self.end_time,      # starts before this one ends
            end_time__gt=self.start_time,      # ends after this one starts
        ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=self.valid_from))
        if self.valid_to:
            clashes = clashes.filter(valid_from__lte=self.valid_to)
        clash = clashes.exclude(pk=self.pk).first()
        if clash:
            raise ValidationError(
                f"This doctor already has an overlapping session: {clash}."
            )
    def __str__(self):
        return f"Doctor #{self.practitioner_id} {self.get_weekday_display()} {self.start_time:%H:%M}-{self.end_time:%H:%M}"

class Slot(models.Model):
    schedule = models.ForeignKey(DoctorSchedule, on_delete=models.PROTECT, related_name="slots")
    facility_id = models.BigIntegerField(db_index=True)
    department_id = models.BigIntegerField(db_index=True)
    practitioner_id = models.BigIntegerField(db_index=True)

    start_at = models.DateTimeField()
    end_at = models.DateTimeField()
    is_blocked = models.BooleanField(default=False, help_text="Doctor on leave or session cancelled")

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["start_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["practitioner_id", "start_at"],
                name="one_slot_per_doctor_per_time",
                violation_error_message="This doctor already has a slot at this time.",
            ),
            models.CheckConstraint(
                condition=Q(end_at__gt=F("start_at")),
                name="slot_end_after_start",
                violation_error_message="Slot must end after it starts.",
            ),
        ]

    def __str__(self):
        return f"Doctor #{self.practitioner_id} {timezone.localtime(self.start_at):%Y-%m-%d %H:%M}"

class Appointment(models.Model):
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

    # These statuses occupy a seat.
    ACTIVE = ["held", "booked", "checked_in", "in_consultation"]
    
    patient_id = models.BigIntegerField(db_index=True)
    slot = models.ForeignKey(Slot, on_delete=models.PROTECT, related_name="appointments")

    practitioner_id = models.BigIntegerField()
    appointment_date = models.DateField()

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.BOOKED)
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.COUNTER)
    hold_expires_at = models.DateTimeField(null=True, blank=True)     # used in 4B
    checked_in_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)
    rescheduled_from = models.ForeignKey(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="rescheduled_to",
        help_text="The earlier appointment this one replaced",
    )
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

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
                fields=["patient_id", "practitioner_id", "appointment_date"],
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

    def __str__(self):
        return f"Patient #{self.patient_id} → {self.slot} ({self.status})"