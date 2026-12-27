
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        (
            "scheduling",
            "0008_remove_appointment_one_active_appointment_per_slot_and_more",
        ),
    ]

    operations = [
        migrations.AddField(
            model_name="doctorschedule",
            name="room",
            field=models.CharField(
                blank=True,
                help_text="Where the doctor sits, e.g. Room 3",
                max_length=40,
            ),
        ),
        migrations.AddField(
            model_name="doctorschedule",
            name="session_type",
            field=models.CharField(
                choices=[
                    (
                        "appointment",
                        "Appointment (timed slots for online and desk bookings)",
                    ),
                    ("walk_in", "Walk-in (token queue, no booked times)"),
                ],
                default="appointment",
                help_text="Appointment sessions get timed slots; walk-in sessions give out tokens.",
                max_length=12,
            ),
        ),
        migrations.AddField(
            model_name="doctorschedule",
            name="walk_in_cutoff_minutes",
            field=models.PositiveSmallIntegerField(
                default=30,
                help_text="Walk-in sessions only: no new tickets this many minutes before the session ends.",
            ),
        ),
    ]