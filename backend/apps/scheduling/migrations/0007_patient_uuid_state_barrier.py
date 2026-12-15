"""State barrier after Patient's physical UUID FK cutover in patients.0004.

patients.0004 has already replaced Appointment.patient_id at the database
level. This migration records the cross-app state boundary without running a
second schema alteration. Keep it dependent on the Patient cutover so Django
never plans Appointment against the old Patient key afterward.
"""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("patients", "0004_patient_uuid_primary_key"),
        ("scheduling", "0006_hms_foreign_key_relationships"),
    ]

    operations = [migrations.RunPython(migrations.RunPython.noop, migrations.RunPython.noop)]
