"""Make each mapping an immutable part of its independently approved profile."""
from django.db import migrations

FORWARD = """
CREATE FUNCTION laboratory_analyzer_guard_mapping() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM 1 FROM laboratory_labinstrumentprofile WHERE id = NEW.profile_id FOR UPDATE;
    IF EXISTS (SELECT 1 FROM laboratory_labinstrumentapproval WHERE profile_id = NEW.profile_id)
       OR NOT EXISTS (
           SELECT 1 FROM laboratory_labinstrumentprofile p
           JOIN laboratory_labinstrument i ON i.id = p.instrument_id
           JOIN laboratory_labparameter par ON par.id = NEW.parameter_id
           JOIN laboratory_labtestversion v ON v.id = par.version_id
           JOIN laboratory_labtest t ON t.id = v.test_id
           WHERE p.id = NEW.profile_id AND v.published_at IS NOT NULL AND t.kind = 'single'
             AND t.facility_id = i.facility_id AND v.department_id = i.department_id
             AND par.unit_id IS NOT DISTINCT FROM NEW.unit_id
       ) THEN
        RAISE EXCEPTION 'Analyzer mapping must pin an exact published parameter in an unapproved profile'
            USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_analyzer_mapping_insert_guard
BEFORE INSERT ON laboratory_labanalyzermapping
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_guard_mapping();

CREATE TRIGGER laboratory_analyzer_mapping_immutable
BEFORE UPDATE OR DELETE ON laboratory_labanalyzermapping
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_append_only();
"""

REVERSE = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM laboratory_labanalyzermapping) THEN
        RAISE EXCEPTION 'Analyzer mapping history must be retained' USING ERRCODE = '23514';
    END IF;
END;
$$;
DROP TRIGGER laboratory_analyzer_mapping_immutable ON laboratory_labanalyzermapping;
DROP TRIGGER laboratory_analyzer_mapping_insert_guard ON laboratory_labanalyzermapping;
DROP FUNCTION laboratory_analyzer_guard_mapping();
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0021_analyzer_mapping")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
