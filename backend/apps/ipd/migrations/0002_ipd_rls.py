from django.db import migrations

RLS_TABLES = (
    "ipd_bedchargerule",
    "ipd_admission",
    "ipd_bedclass",
    "ipd_bed",
    "ipd_bedevent",
    "ipd_bedreservation",
    "ipd_bedstay",
    "ipd_checklistitem",
    "ipd_checklisttick",
    "ipd_discharge",
    "ipd_dischargesummary",
    "ipd_doctorhandover",
    "ipd_fluidentry",
    "ipd_gatepass",
    "ipd_medicationorder",
    "ipd_doserecord",
    "ipd_room",
    "ipd_settlementclearance",
    "ipd_shifthandover",
    "ipd_shiftacknowledgement",
    "ipd_shifthandoveritem",
    "ipd_summaryaddendum",
    "ipd_summaryversion",
    "ipd_ward",
    "ipd_wardnote",
    "ipd_admissionparticulars",
)


def apply_ipd_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in RLS_TABLES:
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


def remove_ipd_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in RLS_TABLES:
            policy = f"{table}_tenant_rls"
            cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):
    dependencies = [("ipd", "0001_initial")]
    operations = [migrations.RunPython(apply_ipd_rls, remove_ipd_rls)]
