"""Protect exact-version synthetic release and withdrawal decisions."""
from django.db import migrations

SQL = """
CREATE FUNCTION laboratory_publication_blocker(target uuid) RETURNS varchar LANGUAGE sql STABLE AS $$
    WITH assessments AS (
        SELECT o.parameter_id, r.number, r.ordered_test_id, n.id AS notification_id, n.assessment
        FROM laboratory_labreportresult m
        JOIN laboratory_labresultset r ON r.id = m.result_set_id
        JOIN laboratory_labobservation o ON o.result_set_id = r.id AND o.generation = r.revision
        LEFT JOIN laboratory_labcriticalnotification n ON n.observation_id = o.id
        WHERE m.version_id = target AND o.value_type IN ('decimal', 'coded')
    )
    SELECT CASE
        WHEN EXISTS (SELECT 1 FROM assessments WHERE notification_id IS NULL OR assessment IN
                     ('assessment_unavailable', 'ambiguous_rule'))
            THEN 'critical_assessment_unresolved'
        WHEN EXISTS (
            SELECT 1 FROM assessments a WHERE a.assessment = 'critical_matched' AND NOT EXISTS (
                SELECT 1 FROM laboratory_labcriticalevent e
                WHERE e.notification_id = a.notification_id AND e.kind = 'acknowledged'
            )
        ) THEN 'critical_acknowledgment_pending'
        WHEN EXISTS (
            SELECT 1 FROM assessments a
            JOIN laboratory_labcriticalnotification older ON older.ordered_test_id = a.ordered_test_id
            JOIN laboratory_labobservation o ON o.id = older.observation_id AND o.parameter_id = a.parameter_id
            JOIN laboratory_labresultset r ON r.id = older.result_set_id AND r.number < a.number
            JOIN laboratory_labcriticalevent sent ON sent.notification_id = older.id AND sent.kind = 'communicated'
            WHERE a.assessment = 'within_limits'
        ) THEN 'critical_correction_pending'
        ELSE ''
    END
$$;

CREATE FUNCTION laboratory_publication_last_issue(report_key uuid) RETURNS uuid LANGUAGE sql STABLE AS $$
    SELECT version_id FROM laboratory_labreportpublication
    WHERE report_id = report_key AND action = 'issue' ORDER BY sequence DESC LIMIT 1
$$;

CREATE FUNCTION laboratory_guard_report_publication() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    v laboratory_labreportversion%ROWTYPE;
    last_issue uuid;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Laboratory publication decisions are append-only' USING ERRCODE = '23514';
    END IF;
    PERFORM id FROM laboratory_labreport WHERE id = NEW.report_id FOR UPDATE;
    SELECT * INTO v FROM laboratory_labreportversion WHERE id = NEW.version_id;
    last_issue := laboratory_publication_last_issue(NEW.report_id);
    IF v.id IS NULL OR v.report_id <> NEW.report_id OR v.sealed_at IS NULL
       OR NEW.actor_id IS DISTINCT FROM NEW.created_by_id OR NEW.actor_id IS DISTINCT FROM NEW.updated_by_id
       OR NEW.sequence <> 1 + COALESCE((
           SELECT max(sequence) FROM laboratory_labreportpublication WHERE report_id = NEW.report_id
       ), 0) THEN
        RAISE EXCEPTION 'Invalid report publication identity or sequence' USING ERRCODE = '23514';
    END IF;

    IF NEW.action IN ('issue', 'disclose') AND (
        NOT laboratory_report_eligible(v.id)
        OR laboratory_publication_blocker(v.id) <> ''
        OR NOT EXISTS (
            SELECT 1 FROM laboratory_labreportartifact a WHERE a.id = NEW.artifact_id
              AND a.version_id = v.id AND a.status = 'ready'
        )
        OR EXISTS (
            SELECT 1 FROM laboratory_labreportpublication p WHERE p.version_id = v.id
              AND p.action IN ('withdraw', 'invalidate')
        )
    ) THEN
        RAISE EXCEPTION 'Laboratory publication has unresolved eligibility or artifact requirements' USING ERRCODE = '23514';
    END IF;

    IF NEW.action IN ('amend', 'issue') THEN
        IF NEW.previous_version_id IS DISTINCT FROM last_issue OR (last_issue IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM laboratory_labreportversion prior WHERE prior.id = last_issue AND prior.number < v.number
        )) THEN
            RAISE EXCEPTION 'Laboratory publication predecessor is not current' USING ERRCODE = '23514';
        END IF;
        IF NEW.action = 'amend' AND (
            NOT laboratory_report_eligible(v.id) OR NOT EXISTS (
                SELECT 1 FROM laboratory_labreportresult fresh WHERE fresh.version_id = v.id AND NOT EXISTS (
                    SELECT 1 FROM laboratory_labreportresult prior WHERE prior.version_id = last_issue
                      AND prior.ordered_test_id = fresh.ordered_test_id AND prior.result_set_id = fresh.result_set_id
                )
            )
        ) THEN
            RAISE EXCEPTION 'A report amendment requires changed independently authorized results' USING ERRCODE = '23514';
        END IF;
        IF NEW.action = 'issue' AND last_issue IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM laboratory_labreportpublication p WHERE p.version_id = v.id
              AND p.action = 'amend' AND p.previous_version_id = last_issue
        ) THEN
            RAISE EXCEPTION 'A replacement issue requires a registered amendment' USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.action IN ('withdraw', 'disclose') THEN
        IF last_issue IS DISTINCT FROM v.id OR (NEW.action = 'disclose' AND NOT EXISTS (
            SELECT 1 FROM laboratory_labreportpublication p WHERE p.version_id = v.id
              AND p.action = 'issue' AND p.artifact_id = NEW.artifact_id
        )) THEN
            RAISE EXCEPTION 'Laboratory publication action requires the exact latest issue' USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.action = 'invalidate' AND v.invalidated_by_id IS DISTINCT FROM NEW.specimen_event_id THEN
        RAISE EXCEPTION 'Laboratory publication invalidation requires the exact specimen event' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_report_publication
BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labreportpublication
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_report_publication();

CREATE FUNCTION laboratory_check_publication_invalidation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.invalidated_by_id IS DISTINCT FROM OLD.invalidated_by_id AND NOT EXISTS (
        SELECT 1 FROM laboratory_labreportpublication p WHERE p.version_id = NEW.id
          AND p.action = 'invalidate' AND p.specimen_event_id = NEW.invalidated_by_id
    ) THEN
        RAISE EXCEPTION 'Laboratory report lifecycle invalidation evidence is required' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER laboratory_check_publication_invalidation
AFTER UPDATE ON laboratory_labreportversion DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION laboratory_check_publication_invalidation();
"""

REVERSE = """
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM laboratory_labreportpublication) THEN
        RAISE EXCEPTION 'Laboratory publication evidence must be retained' USING ERRCODE = '23514';
    END IF;
END $$;
DROP TRIGGER laboratory_check_publication_invalidation ON laboratory_labreportversion;
DROP TRIGGER laboratory_guard_report_publication ON laboratory_labreportpublication;
DROP FUNCTION laboratory_check_publication_invalidation();
DROP FUNCTION laboratory_guard_report_publication();
DROP FUNCTION laboratory_publication_last_issue(uuid);
DROP FUNCTION laboratory_publication_blocker(uuid);
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0017_report_publication")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
