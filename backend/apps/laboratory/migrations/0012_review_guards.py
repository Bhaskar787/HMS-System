"""Seal review decisions, their actor separation, and correction lineage."""
from importlib import import_module

from django.db import migrations

preceding = import_module("apps.laboratory.migrations.0010_result_guards")
old_begin = preceding.FORWARD.index("CREATE FUNCTION laboratory_guard_result_set()")
old_end = preceding.FORWARD.index("CREATE TRIGGER laboratory_guard_result_set ", old_begin)
OLD_RESULT_GUARD = preceding.FORWARD[old_begin:old_end].replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
OLD_ORDER_GUARD = preceding.ORDER_GUARD

RESULT_GUARD = OLD_RESULT_GUARD.replace(
    "    IF TG_OP = 'INSERT' THEN",
    """    IF TG_OP = 'INSERT' THEN
        IF NEW.supersedes_id IS DISTINCT FROM (
            SELECT id FROM laboratory_labresultset WHERE ordered_test_id = NEW.ordered_test_id
            ORDER BY number DESC LIMIT 1
        ) OR (NEW.supersedes_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM laboratory_labresultset WHERE id = NEW.supersedes_id
              AND (invalidated_by_id IS NOT NULL OR state = 'returned')
        )) THEN
            RAISE EXCEPTION 'New laboratory revision requires the exact eligible predecessor' USING ERRCODE = '23514';
        END IF;""",
).replace(
    "ARRAY['revision', 'state', 'submitted_by_id', 'submitted_at',",
    "ARRAY['revision', 'state', 'review_version', 'submitted_by_id', 'submitted_at',",
).replace(
    "        IF NEW.revision = OLD.revision AND NEW.state = OLD.state",
    "        IF NEW.revision = OLD.revision AND NEW.state = OLD.state AND NEW.review_version = OLD.review_version",
).replace(
    "    ELSIF OLD.state = 'working' AND laboratory_result_ready(OLD.ordered_test_id)",
    """    ELSIF NEW.revision = OLD.revision AND NEW.review_version = OLD.review_version + 1
       AND NEW.submitted_at IS NOT DISTINCT FROM OLD.submitted_at
       AND NEW.submitted_by_id IS NOT DISTINCT FROM OLD.submitted_by_id
       AND EXISTS (
           SELECT 1 FROM laboratory_labreviewdecision d
           WHERE d.result_set_id = OLD.id AND d.sequence = NEW.review_version
             AND d.reviewer_id = NEW.updated_by_id AND d.sealed_revision = OLD.revision
             AND (
                 (d.action = 'verify' AND OLD.state = 'submitted' AND NEW.state = 'verified')
                 OR (d.action = 'authorize' AND OLD.state = 'verified' AND NEW.state = 'authorized')
                 OR (d.action = 'return' AND OLD.state IN ('submitted', 'verified') AND NEW.state = 'returned')
             )
       ) THEN
        RETURN NEW;
    ELSIF OLD.state = 'working' AND NEW.review_version = OLD.review_version
       AND laboratory_result_ready(OLD.ordered_test_id)""",
)
ORDER_GUARD = OLD_ORDER_GUARD.replace(
    "state = 'submitted' AND invalidated_by_id IS NULL",
    "state IN ('submitted', 'verified', 'authorized') AND invalidated_by_id IS NULL",
)

FORWARD = """
-- C4A4A inferred predecessor relationships from uninterrupted result numbering.
ALTER TABLE laboratory_labresultset DISABLE TRIGGER laboratory_guard_result_set;
WITH lineage AS (
    SELECT id, lag(id) OVER (PARTITION BY ordered_test_id ORDER BY number) AS predecessor
    FROM laboratory_labresultset
)
UPDATE laboratory_labresultset r SET supersedes_id = lineage.predecessor
FROM lineage WHERE r.id = lineage.id AND lineage.predecessor IS NOT NULL;
SET CONSTRAINTS ALL IMMEDIATE;
ALTER TABLE laboratory_labresultset ENABLE TRIGGER laboratory_guard_result_set;

CREATE FUNCTION laboratory_review_integrity(result_id uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1 FROM laboratory_labresultset r
        JOIN laboratory_laborderedtest i ON i.id = r.ordered_test_id
        JOIN laboratory_labtestversion v ON v.id = r.test_version_id
        WHERE r.id = result_id AND r.invalidated_by_id IS NULL AND i.test_version_id = r.test_version_id
          AND v.published_at IS NOT NULL AND laboratory_result_ready(i.id)
          AND NOT EXISTS (
              SELECT 1 FROM laboratory_labresultset newer WHERE newer.ordered_test_id = i.id AND newer.number > r.number
          )
          AND NOT EXISTS (
              SELECT 1 FROM laboratory_labobservationsample l
              JOIN laboratory_labspecimenassignment a ON a.id = l.assignment_id
              JOIN laboratory_labspecimen s ON s.id = a.specimen_id
              WHERE l.result_set_id = r.id AND l.observation_id IS NULL
                AND (a.ordered_test_id <> i.id OR a.deactivated_by_id IS NOT NULL OR s.status <> 'accepted')
          )
          AND NOT EXISTS (
              SELECT 1 FROM laboratory_labspecimenrequirement req
              WHERE req.version_id = r.test_version_id AND req.required AND NOT EXISTS (
                  SELECT 1 FROM laboratory_labobservationsample l
                  JOIN laboratory_labspecimenassignment a ON a.id = l.assignment_id
                  WHERE l.result_set_id = r.id AND l.observation_id IS NULL AND a.requirement_id = req.id
              )
          )
          AND NOT EXISTS (
              SELECT 1 FROM laboratory_labparameter p WHERE p.version_id = r.test_version_id AND p.required
              AND NOT EXISTS (
                  SELECT 1 FROM laboratory_labobservation o WHERE o.result_set_id = r.id
                    AND o.generation = r.revision AND o.parameter_id = p.id
              )
          )
          AND EXISTS (SELECT 1 FROM laboratory_labobservation WHERE result_set_id = r.id AND generation = r.revision)
          AND NOT EXISTS (
              SELECT 1 FROM laboratory_labobservation o JOIN laboratory_labparameter p ON p.id = o.parameter_id
              WHERE o.result_set_id = r.id AND o.generation = r.revision AND (
                  p.version_id <> r.test_version_id OR p.value_type <> o.value_type
                  OR (o.availability = 'observed' AND (
                      p.unit_id IS DISTINCT FROM o.unit_id OR NOT EXISTS (
                          SELECT 1 FROM laboratory_labobservationsample l
                          JOIN laboratory_labobservationsample base
                            ON base.result_set_id = r.id AND base.assignment_id = l.assignment_id
                           AND base.observation_id IS NULL
                          WHERE l.result_set_id = r.id AND l.observation_id = o.id
                      )
                  ))
              )
          )
    )
$$;

CREATE FUNCTION laboratory_guard_review_decision() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    target laboratory_labresultset%ROWTYPE;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Laboratory review decisions are append-only' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO target FROM laboratory_labresultset WHERE id = NEW.result_set_id FOR UPDATE;
    IF target.id IS NULL OR NEW.result_number <> target.number OR NEW.sealed_revision <> target.revision
       OR NEW.sequence <> target.review_version + 1
       OR NOT (
           (target.state = 'submitted' AND NEW.sequence = 1 AND NEW.action IN ('verify', 'return'))
           OR (target.state = 'verified' AND NEW.sequence = 2 AND NEW.action IN ('authorize', 'return'))
       )
       OR NOT laboratory_review_integrity(target.id)
       OR NEW.reviewer_id IS DISTINCT FROM NEW.created_by_id OR NEW.reviewer_id IS DISTINCT FROM NEW.updated_by_id
       OR NEW.reviewer_id IN (target.entered_by_id, target.submitted_by_id)
       OR EXISTS (
           SELECT 1 FROM laboratory_labobservation
           WHERE result_set_id = target.id AND created_by_id = NEW.reviewer_id
       )
       OR EXISTS (
           SELECT 1 FROM core_securityauditevent
           WHERE facility_id = NEW.facility_id AND actor_id = NEW.reviewer_id
             AND resource_type = 'laboratory.labresultset' AND resource_id = target.id::text
             AND action = 'laboratory.result.updated' AND result = 'success'
       )
       OR (NEW.sequence = 2 AND NOT EXISTS (
           SELECT 1 FROM laboratory_labreviewdecision d WHERE d.result_set_id = target.id
             AND d.sequence = 1 AND d.action = 'verify' AND d.reviewer_id <> NEW.reviewer_id
       ))
       OR (NEW.action = 'authorize' AND EXISTS (
           SELECT 1 FROM laboratory_labobservation o WHERE o.result_set_id = target.id AND o.generation = target.revision
             AND (o.reference_status IN ('missing', 'ambiguous') OR o.availability = 'unavailable')
       ))
       OR NOT EXISTS (
           SELECT 1 FROM laboratory_laborderedtest i JOIN laboratory_laborder o ON o.id = i.order_id
           JOIN identity_practitionerprofile p ON p.id = NEW.practitioner_id
           JOIN identity_staffprofile s ON s.id = p.staff_id
           JOIN identity_user u ON u.id = s.user_id
           WHERE i.id = target.ordered_test_id AND s.user_id = NEW.reviewer_id AND u.is_active AND s.status = 'active'
             AND s.facility_id = o.facility_id AND NEW.facility_id = o.facility_id
             AND NEW.department_id = o.performing_department_id AND btrim(p.registration_no) <> ''
             AND p.council = CASE WHEN NEW.sequence = 1 THEN 'NHPC' ELSE 'NMC' END
       ) THEN
        RAISE EXCEPTION 'Laboratory decision violates sealed review requirements' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_review_decision BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labreviewdecision
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_review_decision();

CREATE FUNCTION laboratory_apply_review_decision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    UPDATE laboratory_labresultset SET review_version = NEW.sequence, updated_by_id = NEW.reviewer_id,
        updated_at = NEW.created_at, state = CASE NEW.action
            WHEN 'verify' THEN 'verified' WHEN 'authorize' THEN 'authorized' ELSE 'returned' END
    WHERE id = NEW.result_set_id;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_apply_review_decision AFTER INSERT ON laboratory_labreviewdecision
FOR EACH ROW EXECUTE FUNCTION laboratory_apply_review_decision();
""" + RESULT_GUARD + ORDER_GUARD

REVERSE = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM laboratory_labreviewdecision) THEN
        RAISE EXCEPTION 'Laboratory review decisions must be retained' USING ERRCODE = '23514';
    END IF;
END;
$$;
DROP TRIGGER laboratory_apply_review_decision ON laboratory_labreviewdecision;
DROP TRIGGER laboratory_guard_review_decision ON laboratory_labreviewdecision;
DROP FUNCTION laboratory_apply_review_decision();
DROP FUNCTION laboratory_guard_review_decision();
DROP FUNCTION laboratory_review_integrity(uuid);
""" + OLD_RESULT_GUARD + OLD_ORDER_GUARD


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0011_review_foundation")]
    operations = [migrations.RunSQL(FORWARD, REVERSE)]
