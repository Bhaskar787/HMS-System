from django.db import migrations

APPEND_ONLY = (
    "pharmacy_dispense",
    "pharmacy_dispenseline",
    "pharmacy_safetyoverride",
    "pharmacy_dispensereturn",
    "pharmacy_controlleddrugregister",
    "pharmacy_controlleddrugcount",
)
RLS_TABLES = (
    *APPEND_ONLY,
    "pharmacy_prescriptionfulfilment",
    "pharmacy_patientallergy",
    "pharmacy_substancegroup",
    "pharmacy_interactionrule",
    "pharmacy_paediatricdoserule",
)


def apply(apps, schema_editor):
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
            CREATE OR REPLACE FUNCTION pharmacy_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN
              RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
            END $$;
            """
        )
        for table in APPEND_ONLY:
            cursor.execute(
                f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION pharmacy_append_only();"
            )


def remove(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in APPEND_ONLY:
            cursor.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table};")
        cursor.execute("DROP FUNCTION IF EXISTS pharmacy_append_only();")
        for table in RLS_TABLES:
            cursor.execute(f"DROP POLICY IF EXISTS {table}_tenant_rls ON {table};")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):
    dependencies = [("pharmacy", "0001_initial")]
    operations = [migrations.RunPython(apply, remove)]
