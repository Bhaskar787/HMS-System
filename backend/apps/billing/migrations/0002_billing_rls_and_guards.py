from django.db import migrations

APPEND_ONLY = (
    "billing_billingsettings",
    "billing_serviceprice",
    "billing_creditnote",
    "billing_creditnoteline",
    "billing_creditapproval",
    "billing_shiftacceptance",
    "billing_receipt",
    "billing_receipttender",
    "billing_depositentry",
)
RLS_TABLES = (
    *APPEND_ONLY,
    "billing_taxrate",
    "billing_payer",
    "billing_serviceitem",
    "billing_packageitem",
    "billing_invoice",
    "billing_invoiceline",
    "billing_cashiershift",
    "billing_refund",
)
GUARDS = """
CREATE OR REPLACE FUNCTION billing_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END $$;

CREATE OR REPLACE FUNCTION billing_guard_finished() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status IN ('finalised', 'closed') THEN
    RAISE EXCEPTION '% % is finished and cannot be changed', TG_TABLE_NAME, OLD.number;
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;

CREATE OR REPLACE FUNCTION billing_guard_line() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid;
BEGIN
  target := CASE WHEN TG_OP = 'INSERT' THEN NEW.invoice_id ELSE OLD.invoice_id END;
  IF EXISTS (SELECT 1 FROM billing_invoice WHERE id = target AND status = 'finalised') THEN
    RAISE EXCEPTION 'lines of a finalised invoice cannot be changed';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;

CREATE TRIGGER billing_invoice_guard BEFORE UPDATE OR DELETE ON billing_invoice
  FOR EACH ROW EXECUTE FUNCTION billing_guard_finished();
CREATE TRIGGER billing_shift_guard BEFORE UPDATE OR DELETE ON billing_cashiershift
  FOR EACH ROW EXECUTE FUNCTION billing_guard_finished();
CREATE TRIGGER billing_line_guard BEFORE INSERT OR UPDATE OR DELETE ON billing_invoiceline
  FOR EACH ROW EXECUTE FUNCTION billing_guard_line();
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
        cursor.execute(GUARDS)
        for table in APPEND_ONLY:
            cursor.execute(
                f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION billing_append_only();")


def remove(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        for table in APPEND_ONLY:
            cursor.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table};")
        for name, table in (("invoice", "invoice"), ("shift", "cashiershift"), ("line", "invoiceline")):
            cursor.execute(f"DROP TRIGGER IF EXISTS billing_{name}_guard ON billing_{table};")
        for function in ("append_only", "guard_finished", "guard_line"):
            cursor.execute(f"DROP FUNCTION IF EXISTS billing_{function}();")
        for table in RLS_TABLES:
            cursor.execute(f"DROP POLICY IF EXISTS {table}_tenant_rls ON {table};")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):
    dependencies = [("billing", "0001_initial")]
    operations = [migrations.RunPython(apply, remove)]
