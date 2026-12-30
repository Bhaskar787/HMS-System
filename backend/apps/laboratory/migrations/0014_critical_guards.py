"""Protect critical assessment provenance and append-only communication events."""
from django.db import migrations

FORWARD = """
CREATE FUNCTION laboratory_guard_critical_assessment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Laboratory critical assessments are append-only' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM laboratory_labresultset r
        JOIN laboratory_laborderedtest i ON i.id = r.ordered_test_id
        JOIN laboratory_laborder o ON o.id = i.order_id
        JOIN laboratory_labobservation v ON v.result_set_id = r.id
        WHERE r.id = NEW.result_set_id AND r.state IN ('verified', 'authorized')
          AND v.id = NEW.observation_id AND v.generation = r.revision AND r.revision = NEW.sealed_revision
          AND o.id = NEW.order_id AND i.id = NEW.ordered_test_id
          AND o.facility_id = NEW.facility_id AND o.performing_department_id = NEW.department_id
          AND laboratory_review_integrity(r.id)
          AND (NEW.recipient_id IS NULL OR (NEW.recipient_id = o.ordering_practitioner_id
                                            AND NEW.assessment = 'critical_matched'))
          AND (NEW.predecessor_id IS NULL OR EXISTS (
              SELECT 1 FROM laboratory_labcriticalnotification prior
              JOIN laboratory_labobservation pv ON pv.id = prior.observation_id
              WHERE prior.id = NEW.predecessor_id AND prior.result_set_id = r.supersedes_id
                AND pv.parameter_id = v.parameter_id
          ))
          AND (NEW.rule_id IS NULL OR EXISTS (
              SELECT 1 FROM laboratory_labreferencerule rule
              WHERE rule.id = NEW.rule_id AND rule.version_id = r.test_version_id
                AND rule.parameter_id = v.parameter_id AND rule.unit_id IS NOT DISTINCT FROM v.unit_id
                AND rule.kind = 'critical' AND rule.approved_at IS NOT NULL AND rule.approved_by_id IS NOT NULL
                AND v.availability = 'observed'
                AND NOT EXISTS (
                    SELECT 1 FROM laboratory_labobservationsample s
                    JOIN laboratory_labspecimenassignment a ON a.id = s.assignment_id
                    JOIN laboratory_labspecimenrequirement req ON req.id = a.requirement_id
                    WHERE s.observation_id = v.id AND (req.id <> rule.specimen_id OR req.method <> rule.method)
                )
                AND (NEW.assessment = 'critical_matched') = CASE v.value_type
                    WHEN 'decimal' THEN COALESCE(v.numeric_value < rule.lower OR
                            (v.numeric_value = rule.lower AND NOT rule.lower_inclusive), false)
                        OR COALESCE(v.numeric_value > rule.upper OR
                            (v.numeric_value = rule.upper AND NOT rule.upper_inclusive), false)
                    WHEN 'coded' THEN rule.coded_values ? v.coded_value
                    ELSE NULL
                END
          ))
    ) THEN
        RAISE EXCEPTION 'Critical assessment violates exact sealed result provenance' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_critical_assessment
BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labcriticalnotification
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_critical_assessment();

CREATE FUNCTION laboratory_guard_critical_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    alert laboratory_labcriticalnotification%ROWTYPE;
    result laboratory_labresultset%ROWTYPE;
    lab_order laboratory_laborder%ROWTYPE;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Laboratory critical events are append-only' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO alert FROM laboratory_labcriticalnotification WHERE id = NEW.notification_id FOR UPDATE;
    SELECT * INTO result FROM laboratory_labresultset WHERE id = alert.result_set_id;
    SELECT * INTO lab_order FROM laboratory_laborder WHERE id = alert.order_id;
    IF alert.id IS NULL OR NEW.actor_id IS DISTINCT FROM NEW.created_by_id
       OR NEW.actor_id IS DISTINCT FROM NEW.updated_by_id
       OR NEW.sequence <> 1 + COALESCE((
           SELECT max(sequence) FROM laboratory_labcriticalevent WHERE notification_id = alert.id
       ), 0) THEN
        RAISE EXCEPTION 'Critical event has invalid actor or sequence' USING ERRCODE = '23514';
    END IF;

    IF NEW.kind IN ('communicated', 'failed', 'recipient_unresolved', 'acknowledged') THEN
        IF alert.assessment <> 'critical_matched' OR result.state <> 'authorized'
           OR result.revision <> alert.sealed_revision OR NOT laboratory_review_integrity(result.id)
           OR EXISTS (
               SELECT 1 FROM laboratory_labcriticalevent
               WHERE notification_id = alert.id AND kind IN ('returned', 'superseded', 'invalidated', 'acknowledged')
           ) OR (NEW.recipient_id IS NOT NULL AND NEW.recipient_id <> lab_order.ordering_practitioner_id)
           OR (NEW.kind = 'communicated' AND NEW.scenario <> 'delivered')
           OR (NEW.kind = 'failed' AND NEW.scenario <> 'failed')
           OR (NEW.kind = 'acknowledged' AND (
               NEW.actor_id <> lab_order.placed_by_id OR NOT EXISTS (
                   SELECT 1 FROM laboratory_labcriticalevent e
                   WHERE e.notification_id = alert.id AND e.kind = 'communicated' AND e.recipient_id = NEW.recipient_id
               )
           )) OR (NEW.kind <> 'acknowledged' AND EXISTS (
               SELECT 1 FROM laboratory_labcriticalevent WHERE notification_id = alert.id AND kind = 'communicated'
           )) THEN
            RAISE EXCEPTION 'Critical command has ineligible result or recipient' USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.kind = 'returned' THEN
        IF result.state <> 'returned' OR NOT EXISTS (
            SELECT 1 FROM laboratory_labreviewdecision d
            WHERE d.id = NEW.review_decision_id AND d.result_set_id = result.id AND d.action = 'return'
              AND d.reviewer_id = NEW.actor_id
        ) THEN
            RAISE EXCEPTION 'Critical return requires the exact review decision' USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.kind = 'superseded' THEN
        IF NOT EXISTS (
            SELECT 1 FROM laboratory_labresultset replacement
            WHERE replacement.id = NEW.replacement_id AND replacement.supersedes_id = result.id
        ) THEN
            RAISE EXCEPTION 'Critical supersession requires the exact replacement revision' USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.kind = 'invalidated' AND result.invalidated_by_id IS DISTINCT FROM NEW.specimen_event_id THEN
        RAISE EXCEPTION 'Critical invalidation requires the exact specimen event' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_critical_event
BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labcriticalevent
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_critical_event();

CREATE FUNCTION laboratory_check_critical_validity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' AND NEW.supersedes_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM laboratory_labcriticalnotification n WHERE n.result_set_id = NEW.supersedes_id
        AND NOT EXISTS (SELECT 1 FROM laboratory_labcriticalevent e WHERE e.notification_id = n.id
                        AND e.kind = 'superseded' AND e.replacement_id = NEW.id)
    ) THEN
        RAISE EXCEPTION 'Critical supersession history is incomplete' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.invalidated_by_id IS DISTINCT FROM OLD.invalidated_by_id AND EXISTS (
        SELECT 1 FROM laboratory_labcriticalnotification n WHERE n.result_set_id = NEW.id
        AND NOT EXISTS (SELECT 1 FROM laboratory_labcriticalevent e WHERE e.notification_id = n.id
                        AND e.kind = 'invalidated' AND e.specimen_event_id = NEW.invalidated_by_id)
    ) THEN
        RAISE EXCEPTION 'Critical specimen invalidation history is incomplete' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'UPDATE' AND NEW.state = 'returned' AND OLD.state <> 'returned' AND EXISTS (
        SELECT 1 FROM laboratory_labcriticalnotification n WHERE n.result_set_id = NEW.id
        AND NOT EXISTS (SELECT 1 FROM laboratory_labcriticalevent e WHERE e.notification_id = n.id AND e.kind = 'returned')
    ) THEN
        RAISE EXCEPTION 'Critical correction return history is incomplete' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER laboratory_check_critical_validity
AFTER INSERT OR UPDATE ON laboratory_labresultset DEFERRABLE INITIALLY DEFERRED
FOR EACH ROW EXECUTE FUNCTION laboratory_check_critical_validity();
"""

REVERSE = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM laboratory_labcriticalnotification) THEN
        RAISE EXCEPTION 'Laboratory critical notification history must be retained' USING ERRCODE = '23514';
    END IF;
END;
$$;
DROP TRIGGER laboratory_check_critical_validity ON laboratory_labresultset;
DROP TRIGGER laboratory_guard_critical_event ON laboratory_labcriticalevent;
DROP TRIGGER laboratory_guard_critical_assessment ON laboratory_labcriticalnotification;
DROP FUNCTION laboratory_check_critical_validity();
DROP FUNCTION laboratory_guard_critical_event();
DROP FUNCTION laboratory_guard_critical_assessment();
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0013_critical_foundation")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
