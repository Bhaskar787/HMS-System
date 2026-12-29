"""Protect pinned specimen context and append-only result history in PostgreSQL."""
from importlib import import_module

from django.db import migrations

prior = import_module("apps.laboratory.migrations.0004_order_guards").SQL
start = prior.index("CREATE FUNCTION laboratory_guard_order_item()")
end = prior.index("CREATE TRIGGER laboratory_guard_order_item ", start)
RESTORE_ORDER_GUARD = prior[start:end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
ORDER_GUARD = RESTORE_ORDER_GUARD.replace(
    "BEGIN\n    IF TG_OP <> 'INSERT'",
    """BEGIN
    IF TG_OP = 'UPDATE' THEN
        IF NEW.kind <> 'test' OR NEW.assigned_to_id IS NULL
           OR NEW.assigned_to_id IS NOT DISTINCT FROM OLD.assigned_to_id
           OR NEW.work_revision <> OLD.work_revision + 1
           OR (to_jsonb(NEW) - ARRAY['assigned_to_id', 'work_revision', 'updated_at', 'updated_by_id'])
               IS DISTINCT FROM
              (to_jsonb(OLD) - ARRAY['assigned_to_id', 'work_revision', 'updated_at', 'updated_by_id'])
           OR EXISTS (SELECT 1 FROM laboratory_labresultset
                      WHERE ordered_test_id = OLD.id AND state = 'submitted' AND invalidated_by_id IS NULL)
           OR NOT laboratory_result_ready(OLD.id)
           OR NOT EXISTS (
               SELECT 1 FROM identity_practitionerprofile p
               JOIN identity_staffprofile s ON s.id = p.staff_id
               JOIN identity_user u ON u.id = s.user_id
               JOIN laboratory_laborder o ON o.id = OLD.order_id
               WHERE p.id = NEW.assigned_to_id AND s.facility_id = o.facility_id
                 AND p.council = 'NHPC' AND btrim(p.registration_no) <> '' AND s.status = 'active' AND u.is_active
           ) THEN
            RAISE EXCEPTION 'Invalid laboratory work assignment update' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF TG_OP = 'INSERT' AND (NEW.assigned_to_id IS NOT NULL OR NEW.work_revision <> 1) THEN
        RAISE EXCEPTION 'New laboratory work must be unassigned' USING ERRCODE = '23514';
    END IF;
    IF TG_OP <> 'INSERT'""",
)

FORWARD = """
CREATE FUNCTION laboratory_result_ready(item uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1 FROM laboratory_laborderedtest i
        JOIN laboratory_laborder o ON o.id = i.order_id
        JOIN laboratory_labspecimenrequirement r ON r.version_id = i.test_version_id AND r.required
        WHERE i.id = item AND i.kind = 'test' AND o.status = 'in_progress'
    ) AND NOT EXISTS (
        SELECT 1 FROM laboratory_labspecimenrequirement r
        JOIN laboratory_laborderedtest i ON i.test_version_id = r.version_id
        WHERE i.id = item AND r.required AND NOT EXISTS (
            SELECT 1 FROM laboratory_labspecimenassignment a
            JOIN laboratory_labspecimen s ON s.id = a.specimen_id
            WHERE a.ordered_test_id = item AND a.requirement_id = r.id
              AND a.deactivated_by_id IS NULL AND s.status = 'accepted'
        )
    )
$$;
""" + ORDER_GUARD + """
CREATE FUNCTION laboratory_guard_result_set() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Laboratory result history cannot be deleted' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.state <> 'working' OR NEW.revision <> 1 OR NEW.invalidated_by_id IS NOT NULL
           OR NEW.number <> 1 + COALESCE((SELECT max(number) FROM laboratory_labresultset
                                          WHERE ordered_test_id = NEW.ordered_test_id), 0)
           OR NOT laboratory_result_ready(NEW.ordered_test_id)
           OR NOT EXISTS (
               SELECT 1 FROM laboratory_laborderedtest i
               JOIN identity_practitionerprofile p ON p.id = i.assigned_to_id
               JOIN identity_staffprofile s ON s.id = p.staff_id
               WHERE i.id = NEW.ordered_test_id AND i.test_version_id = NEW.test_version_id
                 AND s.user_id = NEW.entered_by_id
           ) THEN
            RAISE EXCEPTION 'Invalid laboratory result foundation' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;

    IF OLD.invalidated_by_id IS NOT NULL
       OR (to_jsonb(NEW) - ARRAY['revision', 'state', 'submitted_by_id', 'submitted_at',
                                 'invalidated_by_id', 'updated_by_id', 'updated_at'])
          IS DISTINCT FROM
          (to_jsonb(OLD) - ARRAY['revision', 'state', 'submitted_by_id', 'submitted_at',
                                 'invalidated_by_id', 'updated_by_id', 'updated_at']) THEN
        RAISE EXCEPTION 'Laboratory result identity is immutable' USING ERRCODE = '23514';
    END IF;
    IF NEW.invalidated_by_id IS NOT NULL THEN
        IF NEW.revision = OLD.revision AND NEW.state = OLD.state
           AND NEW.submitted_by_id IS NOT DISTINCT FROM OLD.submitted_by_id
           AND NEW.submitted_at IS NOT DISTINCT FROM OLD.submitted_at
           AND EXISTS (
               SELECT 1 FROM laboratory_labobservationsample l
               JOIN laboratory_labspecimenassignment a ON a.id = l.assignment_id
               JOIN laboratory_labspecimenevent e ON e.specimen_id = a.specimen_id
               WHERE l.result_set_id = OLD.id AND l.observation_id IS NULL
                 AND e.id = NEW.invalidated_by_id AND e.kind = 'invalidated' AND e.id = a.deactivated_by_id
           ) THEN
            RETURN NEW;
        END IF;
    ELSIF OLD.state = 'working' AND laboratory_result_ready(OLD.ordered_test_id)
       AND EXISTS (
           SELECT 1 FROM laboratory_laborderedtest i
           JOIN identity_practitionerprofile p ON p.id = i.assigned_to_id
           JOIN identity_staffprofile s ON s.id = p.staff_id
           WHERE i.id = OLD.ordered_test_id AND s.user_id = NEW.updated_by_id
       )
       AND NOT EXISTS (
           SELECT 1 FROM laboratory_labobservationsample l
           JOIN laboratory_labspecimenassignment a ON a.id = l.assignment_id
           JOIN laboratory_labspecimen s ON s.id = a.specimen_id
           WHERE l.result_set_id = OLD.id AND l.observation_id IS NULL
             AND (a.deactivated_by_id IS NOT NULL OR s.status <> 'accepted')
       ) THEN
        IF NEW.state = 'working' AND NEW.revision = OLD.revision + 1 THEN
            RETURN NEW;
        END IF;
        IF NEW.state = 'submitted' AND NEW.revision = OLD.revision
           AND NEW.submitted_by_id = NEW.updated_by_id
           AND EXISTS (SELECT 1 FROM laboratory_labobservation
                       WHERE result_set_id = OLD.id AND generation = OLD.revision)
           AND NOT EXISTS (
               SELECT 1 FROM laboratory_labparameter p
               WHERE p.version_id = OLD.test_version_id AND p.required AND NOT EXISTS (
                   SELECT 1 FROM laboratory_labobservation o
                   WHERE o.result_set_id = OLD.id AND o.generation = OLD.revision AND o.parameter_id = p.id
               )
           ) THEN
            RETURN NEW;
        END IF;
    END IF;
    RAISE EXCEPTION 'Laboratory result cannot make this transition' USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER laboratory_guard_result_set BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labresultset
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_result_set();

CREATE FUNCTION laboratory_guard_observation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Laboratory observations are append-only' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM laboratory_labresultset r
        JOIN laboratory_labparameter p ON p.version_id = r.test_version_id
        WHERE r.id = NEW.result_set_id AND p.id = NEW.parameter_id AND p.value_type = NEW.value_type
          AND r.state = 'working' AND r.invalidated_by_id IS NULL AND r.revision = NEW.generation
          AND (
              NEW.availability = 'unavailable'
              OR (p.value_type = 'decimal' AND NEW.unit_id IS NOT DISTINCT FROM p.unit_id
                  AND NEW.numeric_literal ~ '^-?[0-9]{1,12}(\\.[0-9]{1,8})?$'
                  AND CASE WHEN NEW.numeric_literal ~ '^-?[0-9]{1,12}(\\.[0-9]{1,8})?$'
                           THEN NEW.numeric_literal::numeric = NEW.numeric_value ELSE false END
                  AND length(split_part(NEW.numeric_literal, '.', 2)) <= p.precision
                  AND NEW.reference_status <> 'not_applicable')
              OR (p.value_type = 'coded' AND p.allowed_values ? NEW.coded_value
                  AND NEW.reference_status <> 'not_applicable')
              OR (p.value_type = 'text' AND NEW.text_value ~ '[^[:space:]]'
                  AND NEW.reference_status = 'not_applicable')
          )
          AND (NEW.reference_rule_id IS NULL OR EXISTS (
              SELECT 1 FROM laboratory_labreferencerule rr WHERE rr.id = NEW.reference_rule_id
              AND rr.version_id = r.test_version_id AND rr.parameter_id = p.id AND rr.kind = 'reference'
              AND rr.approved_at IS NOT NULL AND rr.approved_by_id IS NOT NULL
          ))
    ) THEN
        RAISE EXCEPTION 'Invalid pinned laboratory observation' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_observation BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labobservation
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_observation();

CREATE FUNCTION laboratory_guard_result_sample() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Laboratory sample provenance is append-only' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM laboratory_labresultset r
        JOIN laboratory_labspecimenassignment a ON a.ordered_test_id = r.ordered_test_id
        JOIN laboratory_labspecimen s ON s.id = a.specimen_id
        WHERE r.id = NEW.result_set_id AND a.id = NEW.assignment_id AND r.state = 'working'
          AND r.invalidated_by_id IS NULL AND a.deactivated_by_id IS NULL AND s.status = 'accepted'
          AND (
              (NEW.observation_id IS NULL AND r.revision = 1)
              OR (EXISTS (
                  SELECT 1 FROM laboratory_labobservation o WHERE o.id = NEW.observation_id
                    AND o.result_set_id = r.id AND o.generation = r.revision AND o.availability = 'observed'
              ) AND EXISTS (
                  SELECT 1 FROM laboratory_labobservationsample l WHERE l.result_set_id = r.id
                    AND l.assignment_id = a.id AND l.observation_id IS NULL
              ))
          )
    ) THEN
        RAISE EXCEPTION 'Invalid laboratory sample provenance' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_result_sample BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labobservationsample
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_result_sample();

CREATE FUNCTION laboratory_check_result_baseline() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM laboratory_labspecimenrequirement r
        WHERE r.version_id = NEW.test_version_id AND r.required AND NOT EXISTS (
            SELECT 1 FROM laboratory_labobservationsample l
            JOIN laboratory_labspecimenassignment a ON a.id = l.assignment_id
            WHERE l.result_set_id = NEW.id AND l.observation_id IS NULL AND a.requirement_id = r.id
        )
    ) THEN
        RAISE EXCEPTION 'Laboratory result requires a complete pinned baseline' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER laboratory_check_result_baseline AFTER INSERT ON laboratory_labresultset
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION laboratory_check_result_baseline();

CREATE FUNCTION laboratory_check_observation_samples() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.availability = 'observed' AND NOT EXISTS (
        SELECT 1 FROM laboratory_labobservationsample WHERE observation_id = NEW.id
    ) THEN
        RAISE EXCEPTION 'Observed laboratory values require accepted specimen provenance' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER laboratory_check_observation_samples AFTER INSERT ON laboratory_labobservation
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION laboratory_check_observation_samples();

CREATE FUNCTION laboratory_check_invalidated_results() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'invalidated' AND EXISTS (
        SELECT 1 FROM laboratory_labresultset r
        JOIN laboratory_labobservationsample l ON l.result_set_id = r.id AND l.observation_id IS NULL
        JOIN laboratory_labspecimenassignment a ON a.id = l.assignment_id
        WHERE a.specimen_id = NEW.id AND r.invalidated_by_id IS NULL
    ) THEN
        RAISE EXCEPTION 'Invalidated laboratory specimen retains usable results' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER laboratory_check_invalidated_results AFTER UPDATE ON laboratory_labspecimen
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION laboratory_check_invalidated_results();
"""

REVERSE = RESTORE_ORDER_GUARD + """
DROP TRIGGER laboratory_check_invalidated_results ON laboratory_labspecimen;
DROP TRIGGER laboratory_check_observation_samples ON laboratory_labobservation;
DROP TRIGGER laboratory_check_result_baseline ON laboratory_labresultset;
DROP TRIGGER laboratory_guard_result_sample ON laboratory_labobservationsample;
DROP TRIGGER laboratory_guard_observation ON laboratory_labobservation;
DROP TRIGGER laboratory_guard_result_set ON laboratory_labresultset;
DROP FUNCTION laboratory_check_invalidated_results();
DROP FUNCTION laboratory_check_observation_samples();
DROP FUNCTION laboratory_check_result_baseline();
DROP FUNCTION laboratory_guard_result_sample();
DROP FUNCTION laboratory_guard_observation();
DROP FUNCTION laboratory_guard_result_set();
DROP FUNCTION laboratory_result_ready(uuid);
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0009_bench_results")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
