from django.db import migrations

RLS_TABLES = (
    "ot_checklistline",
    "ot_checklistrecord",
    "ot_checklistanswer",
    "ot_operation",
    "ot_implant",
    "ot_operationconsent",
    "ot_operationnote",
    "ot_operationnoteaddendum",
    "ot_operationnoteversion",
    "ot_operationreturn",
    "ot_procedure",
    "ot_theatre",
    "ot_bookingchange",
    "ot_theatrechargerule",
    "ot_theatreentry",
)


def apply_ot_rls(apps, schema_editor):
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


def remove_ot_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in RLS_TABLES:
            policy = f"{table}_tenant_rls"
            cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):
    dependencies = [("ot", "0001_initial")]
    operations = [migrations.RunPython(apply_ot_rls, remove_ot_rls)]
