import django.db.models.deletion
from django.db import migrations, models


def backfill_patient_tenants(apps, schema_editor):
    with schema_editor.connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE patients_patient p
            SET tenant_id = f.tenant_id
            FROM core_facility f
            WHERE p.registered_facility_id = f.id AND p.tenant_id IS NULL
            """
        )


def apply_patient_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        table = "patients_patient"
        policy = f"{table}_tenant_rls"
        cursor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
        cursor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
        cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
        cursor.execute(
            f"""
            CREATE POLICY {policy} ON {table}
              USING (
                NULLIF(current_setting('app.current_tenant_id', true), '') IS NULL
                OR tenant_id::text = current_setting('app.current_tenant_id', true)
              )
              WITH CHECK (
                NULLIF(current_setting('app.current_tenant_id', true), '') IS NULL
                OR tenant_id::text = current_setting('app.current_tenant_id', true)
              );
            """
        )


def remove_patient_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        table = "patients_patient"
        policy = f"{table}_tenant_rls"
        cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
        cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):

    dependencies = [
        ("core", "0007_saas_tenants_and_rls"),
        ("patients", "0009_patientdepartmentaccessrequest_and_more"),
    ]

    operations = [
        migrations.AddField(
            model_name="patient",
            name="tenant",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="patients",
                to="core.tenant",
            ),
        ),
        migrations.RunPython(backfill_patient_tenants, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="patient",
            name="tenant",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                related_name="patients",
                to="core.tenant",
            ),
        ),
        migrations.RunPython(apply_patient_rls, remove_patient_rls),
    ]
