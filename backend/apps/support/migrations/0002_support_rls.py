"""PostgreSQL row-level security for all support tables and append-only triggers for statutory registers."""
from django.db import migrations

RLS_TABLES = (
    "support_sterilisermachine",
    "support_sterilisationcycle",
    "support_instrumenttray",
    "support_sterilisationcycletray",
    "support_trayissue",
    "support_diettype",
    "support_dietorder",
    "support_mealdelivery",
    "support_cleaningtask",
    "support_laundrybatch",
    "support_ambulancevehicle",
    "support_ambulancetrip",
    "support_equipmentasset",
    "support_maintenanceschedule",
    "support_breakdownticket",
    "support_recordfolder",
    "support_codingreview",
    "support_birthregister",
    "support_deathregister",
    "support_feedbackconfig",
    "support_feedbackentry",
)

APPEND_ONLY_TABLES = (
    "support_birthregister",
    "support_deathregister",
)


def apply_support_rls(apps, schema_editor):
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
        cursor.execute(
            """
            CREATE FUNCTION support_register_append_only_guard() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
                RAISE EXCEPTION 'Statutory register entries are append-only' USING ERRCODE = '23514';
            END $$;
            """
        )
        for table in APPEND_ONLY_TABLES:
            cursor.execute(
                f"""
                CREATE TRIGGER {table}_append_only_guard
                BEFORE UPDATE OR DELETE ON {table}
                FOR EACH ROW EXECUTE FUNCTION support_register_append_only_guard();
                """
            )


def remove_support_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in APPEND_ONLY_TABLES:
            cursor.execute(f"DROP TRIGGER IF EXISTS {table}_append_only_guard ON {table};")
        cursor.execute("DROP FUNCTION IF EXISTS support_register_append_only_guard();")
        for table in RLS_TABLES:
            policy = f"{table}_tenant_rls"
            cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
            cursor.execute(f"ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY;")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):
    dependencies = [("support", "0001_initial")]
    operations = [migrations.RunPython(apply_support_rls, remove_support_rls)]
