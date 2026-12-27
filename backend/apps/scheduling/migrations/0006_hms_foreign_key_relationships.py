from django.core.exceptions import ImproperlyConfigured
from django.db import migrations, models
import django.db.models.deletion


def refuse_reverse_with_data(apps, schema_editor):
    """Never reverse the relationship migration after scheduling starts using the FKs."""
    Schedule = apps.get_model("scheduling", "DoctorSchedule")
    Slot = apps.get_model("scheduling", "Slot")
    Appointment = apps.get_model("scheduling", "Appointment")
    counts = {
        "DoctorSchedule": Schedule.objects.using(schema_editor.connection.alias).count(),
        "Slot": Slot.objects.using(schema_editor.connection.alias).count(),
        "Appointment": Appointment.objects.using(schema_editor.connection.alias).count(),
    }
    populated = {name: count for name, count in counts.items() if count}
    if populated:
        details = ", ".join(f"{name}={count}" for name, count in populated.items())
        raise ImproperlyConfigured(
            "Scheduling relationship migration cannot be reversed while rows exist "
            f"({details}); FK values cannot be losslessly converted to the old raw-ID schema."
        )


def refuse_unmapped_legacy_rows(apps, schema_editor):
    """Keep every unknown legacy integer intact by refusing an inferred mapping."""
    Schedule = apps.get_model("scheduling", "DoctorSchedule")
    Slot = apps.get_model("scheduling", "Slot")
    Appointment = apps.get_model("scheduling", "Appointment")
    counts = {
        "DoctorSchedule": Schedule.objects.using(schema_editor.connection.alias).count(),
        "Slot": Slot.objects.using(schema_editor.connection.alias).count(),
        "Appointment": Appointment.objects.using(schema_editor.connection.alias).count(),
    }
    populated = {name: count for name, count in counts.items() if count}
    if populated:
        details = ", ".join(f"{name}={count}" for name, count in populated.items())
        raise ImproperlyConfigured(
            "Scheduling relationship migration stopped before changing schema or data. "
            f"Legacy rows exist ({details}); no authoritative mapping for practitioner_id "
            "is available. Preserve/export these records and provide a reviewed mapping "
            "before attempting this migration again."
        )


class Migration(migrations.Migration):
    dependencies = [
        ("core", "0004_security_audit_events"),
        ("identity", "0008_active_role_assignment_constraints"),
        ("patients", "0003_contact_value_not_blank"),
        ("scheduling", "0005_appointment_held_needs_expiry"),
    ]

    operations = [
        # This preflight runs before any schema operation. A populated legacy
        # database is left exactly as-is until a real mapping is reviewed.
        migrations.RunPython(refuse_unmapped_legacy_rows, migrations.RunPython.noop),
        migrations.RenameField("doctorschedule", "facility_id", "legacy_facility_id"),
        migrations.RenameField("doctorschedule", "department_id", "legacy_department_id"),
        migrations.RenameField("doctorschedule", "practitioner_id", "legacy_practitioner_id"),
        migrations.RenameField("slot", "facility_id", "legacy_facility_id"),
        migrations.RenameField("slot", "department_id", "legacy_department_id"),
        migrations.RenameField("slot", "practitioner_id", "legacy_practitioner_id"),
        migrations.RenameField("appointment", "patient_id", "legacy_patient_id"),
        migrations.RenameField("appointment", "practitioner_id", "legacy_practitioner_id"),
        migrations.AddField(
            model_name="doctorschedule", name="facility",
            field=models.ForeignKey(
                to="core.facility", null=True,
                on_delete=django.db.models.deletion.PROTECT, related_name="doctor_schedules",
            ),
        ),
        migrations.AddField(
            model_name="doctorschedule", name="department",
            field=models.ForeignKey(
                to="core.department", null=True,
                on_delete=django.db.models.deletion.PROTECT, related_name="doctor_schedules",
            ),
        ),
        migrations.AddField(
            model_name="doctorschedule", name="practitioner",
            field=models.ForeignKey(
                to="identity.practitionerprofile", null=True,
                on_delete=django.db.models.deletion.PROTECT, related_name="doctor_schedules",
            ),
        ),
        migrations.AddField(
            model_name="slot", name="facility",
            field=models.ForeignKey(
                to="core.facility", null=True,
                on_delete=django.db.models.deletion.PROTECT, related_name="schedule_slots",
            ),
        ),
        migrations.AddField(
            model_name="slot", name="department",
            field=models.ForeignKey(
                to="core.department", null=True,
                on_delete=django.db.models.deletion.PROTECT, related_name="schedule_slots",
            ),
        ),
        migrations.AddField(
            model_name="slot", name="practitioner",
            field=models.ForeignKey(
                to="identity.practitionerprofile", null=True,
                on_delete=django.db.models.deletion.PROTECT, related_name="schedule_slots",
            ),
        ),
        migrations.AddField(
            model_name="appointment", name="patient",
            field=models.ForeignKey(
                to="patients.patient", null=True,
                on_delete=django.db.models.deletion.PROTECT, related_name="appointments",
            ),
        ),
        migrations.AddField(
            model_name="appointment", name="practitioner",
            field=models.ForeignKey(
                to="identity.practitionerprofile", null=True,
                on_delete=django.db.models.deletion.PROTECT, related_name="appointments",
            ),
        ),
        migrations.RemoveConstraint("slot", "one_slot_per_doctor_per_time"),
        migrations.RemoveConstraint("appointment", "one_active_appointment_per_patient_doctor_day"),
        migrations.AddConstraint(
            model_name="slot",
            constraint=models.UniqueConstraint(
                fields=("practitioner", "start_at"), name="one_slot_per_doctor_per_time",
                violation_error_message="This doctor already has a slot at this time.",
            ),
        ),
        migrations.AddConstraint(
            model_name="appointment",
            constraint=models.UniqueConstraint(
                condition=models.Q(status__in=["held", "booked", "checked_in"]),
                fields=("patient", "practitioner", "appointment_date"),
                name="one_active_appointment_per_patient_doctor_day",
                violation_error_message="Patient already has an appointment with this doctor on this day.",
            ),
        ),
        migrations.AlterModelOptions(
            name="doctorschedule",
            options={"ordering": ["practitioner_id", "weekday", "start_time"]},
        ),
        migrations.RemoveField("doctorschedule", "legacy_facility_id"),
        migrations.RemoveField("doctorschedule", "legacy_department_id"),
        migrations.RemoveField("doctorschedule", "legacy_practitioner_id"),
        migrations.RemoveField("slot", "legacy_facility_id"),
        migrations.RemoveField("slot", "legacy_department_id"),
        migrations.RemoveField("slot", "legacy_practitioner_id"),
        migrations.RemoveField("appointment", "legacy_patient_id"),
        migrations.RemoveField("appointment", "legacy_practitioner_id"),
        migrations.AlterField(
            model_name="doctorschedule", name="facility",
            field=models.ForeignKey(
                to="core.facility",
                on_delete=django.db.models.deletion.PROTECT, related_name="doctor_schedules",
            ),
        ),
        migrations.AlterField(
            model_name="doctorschedule", name="department",
            field=models.ForeignKey(
                to="core.department",
                on_delete=django.db.models.deletion.PROTECT, related_name="doctor_schedules",
            ),
        ),
        migrations.AlterField(
            model_name="doctorschedule", name="practitioner",
            field=models.ForeignKey(
                to="identity.practitionerprofile",
                on_delete=django.db.models.deletion.PROTECT, related_name="doctor_schedules",
            ),
        ),
        migrations.AlterField(
            model_name="slot", name="facility",
            field=models.ForeignKey(
                to="core.facility",
                on_delete=django.db.models.deletion.PROTECT, related_name="schedule_slots",
            ),
        ),
        migrations.AlterField(
            model_name="slot", name="department",
            field=models.ForeignKey(
                to="core.department",
                on_delete=django.db.models.deletion.PROTECT, related_name="schedule_slots",
            ),
        ),
        migrations.AlterField(
            model_name="slot", name="practitioner",
            field=models.ForeignKey(
                to="identity.practitionerprofile",
                on_delete=django.db.models.deletion.PROTECT, related_name="schedule_slots",
            ),
        ),
        migrations.AlterField(
            model_name="appointment", name="patient",
            field=models.ForeignKey(
                to="patients.patient",
                on_delete=django.db.models.deletion.PROTECT, related_name="appointments",
            ),
        ),
        migrations.AlterField(
            model_name="appointment", name="practitioner",
            field=models.ForeignKey(
                to="identity.practitionerprofile",
                on_delete=django.db.models.deletion.PROTECT, related_name="appointments",
            ),
        ),
        migrations.RunPython(migrations.RunPython.noop, refuse_reverse_with_data),
    ]
