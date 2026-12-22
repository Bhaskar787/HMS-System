import datetime
from zoneinfo import ZoneInfo

from django.db import migrations, models


def snapshot_session_ends(apps, schema_editor):
    Appointment = apps.get_model("scheduling", "Appointment")
    nepal = ZoneInfo("Asia/Kathmandu")
    alias = schema_editor.connection.alias
    for appointment in Appointment.objects.using(alias).select_related("slot__schedule").iterator():
        slot = appointment.slot
        day = slot.start_at.astimezone(nepal).date()
        end = datetime.datetime.combine(day, slot.schedule.end_time, tzinfo=nepal)
        # Legacy schedules may have been edited after the booking.
        end = max(end, slot.end_at)
        Appointment.objects.using(alias).filter(pk=appointment.pk).update(session_ends_at=end)


class Migration(migrations.Migration):
    dependencies = [("scheduling", "0008_remove_appointment_one_active_appointment_per_slot_and_more")]
    operations = [
        migrations.AddField(model_name="appointment", name="session_ends_at",
                            field=models.DateTimeField(null=True, editable=False)),
        migrations.RunPython(snapshot_session_ends, migrations.RunPython.noop),
        migrations.AlterField(model_name="appointment", name="session_ends_at",
                              field=models.DateTimeField(editable=False)),
    ]
