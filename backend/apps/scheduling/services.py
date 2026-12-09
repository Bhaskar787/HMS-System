import datetime as dt

from django.utils import timezone

from .models import DoctorSchedule, Slot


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