"""Row-level tenant isolation, and database guards that keep findings tied to an open result."""
from django.db import migrations

LISTS = ("microbiology_organism", "microbiology_antibiotic")
FINDINGS = {"microbiology_culturefinding": "culture", "microbiology_histologyfinding": "histopathology"}
PARTS = {
    "microbiology_isolate": "SELECT f.result_set_id, f.generation FROM microbiology_culturefinding f WHERE f.id = NEW.finding_id",
    "microbiology_susceptibility": (
        "SELECT f.result_set_id, f.generation FROM microbiology_culturefinding f "
        "JOIN microbiology_isolate i ON i.finding_id = f.id WHERE i.id = NEW.isolate_id"),
    "microbiology_tissueblock": "SELECT f.result_set_id, f.generation FROM microbiology_histologyfinding f WHERE f.id = NEW.finding_id",
}
TABLES = (*LISTS, *FINDINGS, *PARTS)
OPEN = "EXISTS (SELECT 1 FROM laboratory_labresultset r WHERE r.id = {result} AND r.state = 'working' " \
       "AND r.invalidated_by_id IS NULL AND r.revision = {generation})"


def rls(table):
    match = ("NULLIF(current_setting('app.current_tenant_id', true), '') IS NULL "
             "OR tenant_id::text = current_setting('app.current_tenant_id', true)")
    return (f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY; ALTER TABLE {table} FORCE ROW LEVEL SECURITY; "
            f"CREATE POLICY {table}_tenant_rls ON {table} USING ({match}) WITH CHECK ({match});")


def no_rls(table):
    return f"DROP POLICY {table}_tenant_rls ON {table}; ALTER TABLE {table} NO FORCE ROW LEVEL SECURITY; ALTER TABLE {table} DISABLE ROW LEVEL SECURITY;"


def guard(table, declare, check):
    return f"""
CREATE FUNCTION {table}_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE target uuid; saved integer;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Culture and histopathology findings are append-only' USING ERRCODE = '23514';
    END IF;
    {declare}
    IF NOT ({check}) THEN
        RAISE EXCEPTION 'Findings belong to the current revision of an open result' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER {table}_guard BEFORE INSERT OR UPDATE OR DELETE ON {table} FOR EACH ROW EXECUTE FUNCTION {table}_guard();
"""


FORWARD = "".join(map(rls, TABLES))
for table, specialty in FINDINGS.items():
    FORWARD += guard(table, "", OPEN.format(result="NEW.result_set_id", generation="NEW.generation") + f"""
        AND EXISTS (SELECT 1 FROM laboratory_labresultset r
            JOIN laboratory_labtestversion v ON v.id = r.test_version_id JOIN laboratory_labtest t ON t.id = v.test_id
            WHERE r.id = NEW.result_set_id AND t.specialty = '{specialty}' AND t.facility_id = NEW.facility_id)""")
for table, parent in PARTS.items():
    FORWARD += guard(table, parent.replace("SELECT f.result_set_id, f.generation", "SELECT f.result_set_id, f.generation INTO target, saved") + ";",
                     OPEN.format(result="target", generation="saved"))
FORWARD += """
CREATE FUNCTION microbiology_list_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' OR (to_jsonb(NEW) - ARRAY['is_active', 'updated_at', 'updated_by_id'])
        IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['is_active', 'updated_at', 'updated_by_id']) THEN
        RAISE EXCEPTION 'Organism and antibiotic entries can only be retired or restored' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE FUNCTION microbiology_submission_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM laboratory_labtestversion v JOIN laboratory_labtest t ON t.id = v.test_id
               WHERE v.id = NEW.test_version_id AND t.specialty <> '')
       AND NOT EXISTS (SELECT 1 FROM microbiology_culturefinding WHERE result_set_id = NEW.id AND generation = NEW.revision)
       AND NOT EXISTS (SELECT 1 FROM microbiology_histologyfinding WHERE result_set_id = NEW.id AND generation = NEW.revision) THEN
        RAISE EXCEPTION 'Findings are required before submission' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER microbiology_submission_guard BEFORE UPDATE ON laboratory_labresultset FOR EACH ROW
    WHEN (OLD.state = 'working' AND NEW.state = 'submitted') EXECUTE FUNCTION microbiology_submission_guard();
"""
for table in LISTS:
    FORWARD += (f"CREATE TRIGGER {table}_guard BEFORE UPDATE OR DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION microbiology_list_guard();")

REVERSE = "DROP TRIGGER microbiology_submission_guard ON laboratory_labresultset; DROP FUNCTION microbiology_submission_guard();"
for table in LISTS:
    REVERSE += f"DROP TRIGGER {table}_guard ON {table};"
REVERSE += "DROP FUNCTION microbiology_list_guard();"
for table in (*FINDINGS, *PARTS):
    REVERSE += f"DROP TRIGGER {table}_guard ON {table}; DROP FUNCTION {table}_guard();"
REVERSE += "".join(map(no_rls, TABLES))


class Migration(migrations.Migration):
    dependencies = [("microbiology", "0001_initial"), ("laboratory", "0027_specialist_guards")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
