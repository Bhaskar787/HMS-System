"""Row-level tenant isolation for enquiries, and append-only history in the database too."""
from django.db import migrations

TABLES = ("call_centre_enquiry", "call_centre_enquiryevent")
MATCH = ("NULLIF(current_setting('app.current_tenant_id', true), '') IS NULL "
         "OR tenant_id::text = current_setting('app.current_tenant_id', true)")
FORWARD = "".join(
    f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY; ALTER TABLE {table} FORCE ROW LEVEL SECURITY; "
    f"CREATE POLICY {table}_tenant_rls ON {table} USING ({MATCH}) WITH CHECK ({MATCH});" for table in TABLES) + """
CREATE FUNCTION call_centre_event_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Enquiry history is append-only' USING ERRCODE = '23514';
END $$;
CREATE TRIGGER call_centre_event_guard BEFORE UPDATE OR DELETE ON call_centre_enquiryevent
    FOR EACH ROW EXECUTE FUNCTION call_centre_event_guard();
"""
REVERSE = "DROP TRIGGER call_centre_event_guard ON call_centre_enquiryevent; DROP FUNCTION call_centre_event_guard();" + "".join(
    f"DROP POLICY {table}_tenant_rls ON {table}; ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY; "
    f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;" for table in TABLES)


class Migration(migrations.Migration):
    dependencies = [("call_centre", "0001_initial")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
