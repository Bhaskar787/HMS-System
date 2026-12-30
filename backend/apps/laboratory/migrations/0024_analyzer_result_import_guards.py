"""Keep exact analyzer provenance attached to each imported observation."""
from django.db import migrations

SQL = """
CREATE TRIGGER laboratory_analyzer_review_immutable
BEFORE UPDATE OR DELETE ON laboratory_labanalyzerreviewattempt
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_append_only();
CREATE TRIGGER laboratory_analyzer_candidate_immutable
BEFORE UPDATE OR DELETE ON laboratory_labanalyzercandidate
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_append_only();
CREATE TRIGGER laboratory_analyzer_import_immutable
BEFORE UPDATE OR DELETE ON laboratory_labanalyzerimport
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_append_only();

CREATE FUNCTION laboratory_analyzer_guard_review() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.specimen_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM laboratory_labanalyzermessage m
        JOIN laboratory_labinstrument i ON i.id = m.instrument_id
        JOIN laboratory_laborder o ON o.facility_id = i.facility_id AND o.performing_department_id = i.department_id
        JOIN laboratory_labspecimen s ON s.order_id = o.id
        WHERE m.id = NEW.message_id AND s.id = NEW.specimen_id
    ) THEN
        RAISE EXCEPTION 'Analyzer review specimen is out of scope' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER laboratory_analyzer_review_scope
BEFORE INSERT ON laboratory_labanalyzerreviewattempt
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_guard_review();

CREATE FUNCTION laboratory_analyzer_guard_candidate() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM laboratory_labanalyzerreviewattempt r
        JOIN laboratory_labanalyzermessage m ON m.id = r.message_id
        JOIN laboratory_labanalyzermapping map ON map.profile_id = m.profile_id
        JOIN laboratory_labparameter p ON p.id = map.parameter_id
        JOIN laboratory_labspecimenassignment a ON a.specimen_id = r.specimen_id
        JOIN laboratory_laborderedtest t ON t.id = a.ordered_test_id
        JOIN laboratory_labspecimen s ON s.id = a.specimen_id
        WHERE r.id = NEW.attempt_id AND r.status = 'validated' AND map.id = NEW.mapping_id
          AND a.id = NEW.assignment_id AND p.version_id = t.test_version_id
          AND a.deactivated_by_id IS NULL AND s.status = 'accepted'
    ) THEN
        RAISE EXCEPTION 'Analyzer candidate is inconsistent with its validation' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER laboratory_analyzer_candidate_scope
BEFORE INSERT ON laboratory_labanalyzercandidate
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_guard_candidate();

CREATE FUNCTION laboratory_analyzer_guard_import() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM laboratory_labanalyzerreviewattempt r
        JOIN laboratory_labanalyzermessage m ON m.id = r.message_id
        JOIN laboratory_labinstrument i ON i.id = m.instrument_id
        WHERE r.id = NEW.attempt_id AND m.id = NEW.message_id AND r.status = 'validated'
          AND i.status = 'active' AND i.active_profile_id = m.profile_id
          AND EXISTS (SELECT 1 FROM laboratory_labanalyzercandidate c WHERE c.attempt_id = r.id)
          AND NOT EXISTS (SELECT 1 FROM laboratory_labanalyzerreviewattempt later
                          WHERE later.message_id = r.message_id AND later.number > r.number)
    ) THEN
        RAISE EXCEPTION 'Analyzer import requires the current validated attempt' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER laboratory_analyzer_import_scope
BEFORE INSERT ON laboratory_labanalyzerimport
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_guard_import();

CREATE FUNCTION laboratory_analyzer_check_observation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.analyzer_candidate_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM laboratory_labanalyzercandidate c
        JOIN laboratory_labanalyzerimport i ON i.attempt_id = c.attempt_id
        JOIN laboratory_labanalyzermapping m ON m.id = c.mapping_id
        JOIN laboratory_labobservationsample l ON l.observation_id = NEW.id AND l.assignment_id = c.assignment_id
        WHERE c.id = NEW.analyzer_candidate_id AND m.parameter_id = NEW.parameter_id
          AND NOT EXISTS (SELECT 1 FROM laboratory_labobservationsample other
                          WHERE other.observation_id = NEW.id AND other.assignment_id <> c.assignment_id)
          AND NOT EXISTS (
              SELECT 1 FROM laboratory_labobservation o WHERE o.analyzer_candidate_id = c.id
                AND (o.result_set_id, o.parameter_id, o.value_type, o.numeric_literal, o.coded_value, o.text_value, o.unit_id)
                    IS DISTINCT FROM (NEW.result_set_id, NEW.parameter_id, NEW.value_type, NEW.numeric_literal,
                                      NEW.coded_value, NEW.text_value, NEW.unit_id)
          )
    ) THEN
        RAISE EXCEPTION 'Imported observation requires exact analyzer and specimen provenance' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER laboratory_analyzer_observation_source
AFTER INSERT ON laboratory_labobservation DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW WHEN (NEW.analyzer_candidate_id IS NOT NULL) EXECUTE FUNCTION laboratory_analyzer_check_observation();
"""

REVERSE = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM laboratory_labanalyzerreviewattempt) THEN
        RAISE EXCEPTION 'Analyzer review and import history must be retained' USING ERRCODE = '23514';
    END IF;
END;
$$;
DROP TRIGGER laboratory_analyzer_observation_source ON laboratory_labobservation;
DROP TRIGGER laboratory_analyzer_import_scope ON laboratory_labanalyzerimport;
DROP TRIGGER laboratory_analyzer_candidate_scope ON laboratory_labanalyzercandidate;
DROP TRIGGER laboratory_analyzer_review_scope ON laboratory_labanalyzerreviewattempt;
DROP TRIGGER laboratory_analyzer_import_immutable ON laboratory_labanalyzerimport;
DROP TRIGGER laboratory_analyzer_candidate_immutable ON laboratory_labanalyzercandidate;
DROP TRIGGER laboratory_analyzer_review_immutable ON laboratory_labanalyzerreviewattempt;
DROP FUNCTION laboratory_analyzer_check_observation();
DROP FUNCTION laboratory_analyzer_guard_import();
DROP FUNCTION laboratory_analyzer_guard_candidate();
DROP FUNCTION laboratory_analyzer_guard_review();
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0023_analyzer_result_import")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
