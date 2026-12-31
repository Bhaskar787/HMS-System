from django.db import migrations

RLS_TABLES = (
    "platform_ops_outboxevent",
    "platform_ops_webhooksubscription",
    "platform_ops_eventdeliverylog",
    "platform_ops_edgenode",
    "platform_ops_zpltemplate",
    "platform_ops_edgequeueitem",
    "platform_ops_downtimesnapshot",
    "platform_ops_downtimebackentry",
    "platform_ops_aifacilityconfig",
    "platform_ops_aiconsent",
    "platform_ops_aisuggestion",
    "platform_ops_aiauditlog",
)


def apply_platform_ops_rls(apps, schema_editor):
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


def remove_platform_ops_rls(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in RLS_TABLES:
            policy = f"{table}_tenant_rls"
            cursor.execute(f"DROP POLICY IF EXISTS {policy} ON {table};")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):
    dependencies = [("platform_ops", "0001_initial")]
    operations = [migrations.RunPython(apply_platform_ops_rls, remove_platform_ops_rls)]
