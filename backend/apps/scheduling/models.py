from django.db import models
from django.db.models import F, Q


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
        return f"Doctor #{self.practitioner_id} {self.start_at:%Y-%m-%d %H:%M}"      
      