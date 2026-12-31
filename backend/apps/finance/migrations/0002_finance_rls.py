from django.db import migrations

RLS_TABLES = (
    "finance_account",
    "finance_fiscalperiod",
    "finance_postingrule",
    "finance_journalentry",
    "finance_journalline",
    "finance_bankstatementline",
    "finance_doctorsharerule",
    "finance_doctorpayoutstatement",
    "finance_doctorpayoutline",
)

GUARDS = """
CREATE OR REPLACE FUNCTION finance_guard_journal() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status IN ('posted', 'reversed') THEN
      RAISE EXCEPTION 'Posted journal entry % cannot be deleted', OLD.number;
    END IF;
    RETURN OLD;
  END IF;
  IF OLD.status = 'reversed' THEN
    RAISE EXCEPTION 'Reversed journal entry % cannot be modified', OLD.number;
  END IF;
  IF OLD.status = 'posted' THEN
    IF NEW.status <> 'reversed'
       OR NEW.number <> OLD.number
       OR NEW.entry_date <> OLD.entry_date
       OR NEW.period_id <> OLD.period_id
       OR NEW.total_debit <> OLD.total_debit
       OR NEW.total_credit <> OLD.total_credit
       OR NEW.description <> OLD.description THEN
      RAISE EXCEPTION 'Posted journal entry % is immutable and can only be reversed', OLD.number;
    END IF;
  END IF;
  RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION finance_guard_journal_line() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid;
BEGIN
  target := CASE WHEN TG_OP = 'INSERT' THEN NEW.entry_id ELSE OLD.entry_id END;
  IF EXISTS (SELECT 1 FROM finance_journalentry WHERE id = target AND status IN ('posted', 'reversed')) THEN
    RAISE EXCEPTION 'Lines of a posted journal entry cannot be modified';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;

CREATE OR REPLACE FUNCTION finance_guard_payout() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF OLD.status IN ('approved', 'posted') THEN
    RAISE EXCEPTION 'Approved doctor payout statement % is immutable', OLD.number;
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;

CREATE TRIGGER finance_journal_guard BEFORE UPDATE OR DELETE ON finance_journalentry
  FOR EACH ROW EXECUTE FUNCTION finance_guard_journal();
CREATE TRIGGER finance_journal_line_guard BEFORE INSERT OR UPDATE OR DELETE ON finance_journalline
  FOR EACH ROW EXECUTE FUNCTION finance_guard_journal_line();
CREATE TRIGGER finance_payout_guard BEFORE UPDATE OR DELETE ON finance_doctorpayoutstatement
  FOR EACH ROW EXECUTE FUNCTION finance_guard_payout();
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


def remove(apps, schema_editor):
    if schema_editor.connection.vendor != "postgresql":
        return
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("DROP TRIGGER IF EXISTS finance_journal_guard ON finance_journalentry;")
        cursor.execute("DROP TRIGGER IF EXISTS finance_journal_line_guard ON finance_journalline;")
        cursor.execute("DROP TRIGGER IF EXISTS finance_payout_guard ON finance_doctorpayoutstatement;")
        cursor.execute("DROP FUNCTION IF EXISTS finance_guard_journal();")
        cursor.execute("DROP FUNCTION IF EXISTS finance_guard_journal_line();")
        cursor.execute("DROP FUNCTION IF EXISTS finance_guard_payout();")
        for table in RLS_TABLES:
            cursor.execute(f"DROP POLICY IF EXISTS {table}_tenant_rls ON {table};")
            cursor.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;")


class Migration(migrations.Migration):
    dependencies = [("finance", "0001_initial")]
    operations = [migrations.RunPython(apply, remove)]
