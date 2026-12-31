from django.db import migrations

APPEND_ONLY = (
    "claims_eligibilitycheck",
    "claims_claimevent",
    "claims_remittanceadvice",
    "claims_remittanceallocation",
)
RLS_TABLES = (
    *APPEND_ONLY,
    "claims_insurancescheme",
    "claims_patientpolicy",
    "claims_preauthorisation",
    "claims_insuranceclaim",
    "claims_claimline",
    "claims_claimdocument",
)

TRIGGER_FN = """
CREATE OR REPLACE FUNCTION claims_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END $$;
"""


def apply(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in RLS_TABLES:
            cursor.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;")
            cursor.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY;")
            cursor.execute(
                f"""
                CREATE POLICY {table}_tenant_rls ON {table}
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
        cursor.execute(TRIGGER_FN)
        for table in APPEND_ONLY:
            cursor.execute(
                f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION claims_append_only();"
            )


def remove(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in APPEND_ONLY:
            cursor.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table};")
        cursor.execute("DROP FUNCTION IF EXISTS claims_append_only();")
        for table in RLS_TABLES:
            cursor.execute(f"DROP POLICY IF EXISTS {table}_tenant_rls ON {table};")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):
    dependencies = [("claims", "0001_initial")]
    operations = [migrations.RunPython(apply, remove)]
