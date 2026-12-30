"""Guard immutable complete manifests, their invalidation, and artifact attempts."""
from django.db import migrations

SQL = """
CREATE FUNCTION laboratory_report_eligible(version_id uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1 FROM laboratory_labreportversion v
        JOIN laboratory_labreport rep ON rep.id = v.report_id
        JOIN laboratory_laborder o ON o.id = rep.order_id
        JOIN patients_patient p ON p.id = o.patient_id
        WHERE v.id = version_id AND v.sealed_at IS NOT NULL AND v.invalidated_by_id IS NULL
          AND p.status = 'active' AND NOT p.is_restricted AND o.status = 'in_progress'
          AND NOT EXISTS (SELECT 1 FROM laboratory_labreportversion newer
                          WHERE newer.report_id = v.report_id AND newer.number > v.number)
          AND EXISTS (SELECT 1 FROM laboratory_labreportresult m WHERE m.version_id = v.id)
          AND NOT EXISTS (
              SELECT 1 FROM laboratory_labreportresult m
              JOIN laboratory_labresultset r ON r.id = m.result_set_id
              WHERE m.version_id = v.id AND (r.state <> 'authorized' OR NOT laboratory_review_integrity(r.id))
          )
    )
$$;

CREATE FUNCTION laboratory_guard_report_identity() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Laboratory report identities are immutable' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM laboratory_laborder o WHERE o.id = NEW.order_id AND o.facility_id = NEW.facility_id)
       OR NEW.number <> 'LR-' || NEW.facility_id::text || '-' ||
       lpad(NEW.sequence::text, greatest(8, length(NEW.sequence::text)), '0') THEN
        RAISE EXCEPTION 'Invalid laboratory report numbering or scope' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_report_identity BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labreport
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_report_identity();

CREATE FUNCTION laboratory_guard_report_version() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Laboratory report versions are retained' USING ERRCODE = '23514';
    ELSIF TG_OP = 'INSERT' THEN
        IF NEW.sealed_at IS NOT NULL OR NEW.invalidated_by_id IS NOT NULL
           OR NEW.number <> 1 + COALESCE((SELECT max(number) FROM laboratory_labreportversion
                                         WHERE report_id = NEW.report_id), 0)
           OR NOT EXISTS (
               SELECT 1 FROM laboratory_labreport p JOIN laboratory_laborder o ON o.id = p.order_id
               WHERE p.id = NEW.report_id AND o.revision = NEW.expected_order_revision AND o.status = 'in_progress'
           ) THEN
            RAISE EXCEPTION 'Invalid laboratory report version identity' USING ERRCODE = '23514';
        END IF;
    ELSIF (to_jsonb(NEW) - ARRAY['sealed_at','invalidated_by_id','updated_at','updated_by_id'])
           IS DISTINCT FROM (to_jsonb(OLD) - ARRAY['sealed_at','invalidated_by_id','updated_at','updated_by_id'])
          OR OLD.invalidated_by_id IS NOT NULL THEN
        RAISE EXCEPTION 'Laboratory report version content is immutable' USING ERRCODE = '23514';
    ELSIF OLD.sealed_at IS NULL AND NEW.sealed_at IS NOT NULL AND NEW.invalidated_by_id IS NULL THEN
        IF NOT EXISTS (SELECT 1 FROM laboratory_labreportresult WHERE version_id = NEW.id)
           OR EXISTS (
               SELECT 1 FROM laboratory_laborderedtest i JOIN laboratory_labreport p ON p.order_id = i.order_id
               WHERE p.id = NEW.report_id AND i.kind = 'test' AND NOT EXISTS (
                   SELECT 1 FROM laboratory_labreportresult m WHERE m.version_id = NEW.id AND m.ordered_test_id = i.id
               )
           ) THEN
            RAISE EXCEPTION 'Laboratory report manifest must cover the complete order' USING ERRCODE = '23514';
        END IF;
    ELSIF OLD.sealed_at IS NULL OR OLD.sealed_at IS DISTINCT FROM NEW.sealed_at OR NEW.invalidated_by_id IS NULL
          OR NOT EXISTS (
              SELECT 1 FROM laboratory_labreportresult m JOIN laboratory_labresultset r ON r.id = m.result_set_id
              WHERE m.version_id = OLD.id AND r.invalidated_by_id = NEW.invalidated_by_id
          ) THEN
        RAISE EXCEPTION 'Invalid laboratory report version transition' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_report_version BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labreportversion
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_report_version();

CREATE FUNCTION laboratory_guard_report_result() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Laboratory report manifests are immutable' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM laboratory_labreportversion v JOIN laboratory_labreport p ON p.id = v.report_id
        JOIN laboratory_laborderedtest i ON i.order_id = p.order_id
        JOIN laboratory_labresultset r ON r.ordered_test_id = i.id
        JOIN laboratory_labreviewdecision verification ON verification.result_set_id = r.id
        JOIN laboratory_labreviewdecision approval ON approval.result_set_id = r.id
        WHERE v.id = NEW.version_id AND v.sealed_at IS NULL AND i.id = NEW.ordered_test_id AND i.kind = 'test'
          AND r.id = NEW.result_set_id AND r.state = 'authorized' AND laboratory_review_integrity(r.id)
          AND verification.id = NEW.verification_id AND verification.action = 'verify' AND verification.sequence = 1
          AND approval.id = NEW.authorization_id AND approval.action = 'authorize' AND approval.sequence = 2
          AND verification.sealed_revision = r.revision AND approval.sealed_revision = r.revision
    ) THEN
        RAISE EXCEPTION 'Laboratory report result has invalid sealed provenance' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_report_result BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labreportresult
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_report_result();

CREATE FUNCTION laboratory_report_version_sealed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM laboratory_labreportversion WHERE id = NEW.id AND sealed_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Laboratory report version must seal before commit' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER laboratory_report_version_sealed AFTER INSERT ON laboratory_labreportversion
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION laboratory_report_version_sealed();

CREATE FUNCTION laboratory_guard_report_artifact() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Laboratory report artifact history is retained' USING ERRCODE = '23514';
    ELSIF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'pending' OR NOT laboratory_report_eligible(NEW.version_id)
           OR NEW.attempt <> 1 + COALESCE((SELECT max(attempt) FROM laboratory_labreportartifact
                                          WHERE version_id = NEW.version_id), 0) THEN
            RAISE EXCEPTION 'Invalid laboratory report artifact attempt' USING ERRCODE = '23514';
        END IF;
    ELSIF OLD.status <> 'pending' OR NEW.status NOT IN ('ready','failed')
       OR (to_jsonb(NEW) - ARRAY['status','finished_at','content_hash','size','failure_code','updated_at','updated_by_id'])
           IS DISTINCT FROM
          (to_jsonb(OLD) - ARRAY['status','finished_at','content_hash','size','failure_code','updated_at','updated_by_id'])
       OR (NEW.status = 'ready' AND (NEW.finished_at > OLD.lease_until OR NOT laboratory_report_eligible(NEW.version_id))) THEN
        RAISE EXCEPTION 'Invalid laboratory report artifact transition' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_report_artifact BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labreportartifact
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_report_artifact();

CREATE FUNCTION laboratory_check_report_invalidation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.invalidated_by_id IS DISTINCT FROM OLD.invalidated_by_id AND EXISTS (
        SELECT 1 FROM laboratory_labreportresult m JOIN laboratory_labreportversion v ON v.id = m.version_id
        WHERE m.result_set_id = NEW.id AND v.invalidated_by_id IS NULL
    ) THEN
        RAISE EXCEPTION 'Report invalidation history is required' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER laboratory_check_report_invalidation AFTER UPDATE ON laboratory_labresultset
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION laboratory_check_report_invalidation();
"""

REVERSE = """
DO $$ BEGIN
    IF EXISTS (SELECT 1 FROM laboratory_labreport) THEN
        RAISE EXCEPTION 'Laboratory report evidence must be retained' USING ERRCODE = '23514';
    END IF;
END $$;
DROP TRIGGER laboratory_check_report_invalidation ON laboratory_labresultset;
DROP TRIGGER laboratory_guard_report_artifact ON laboratory_labreportartifact;
DROP TRIGGER laboratory_report_version_sealed ON laboratory_labreportversion;
DROP TRIGGER laboratory_guard_report_result ON laboratory_labreportresult;
DROP TRIGGER laboratory_guard_report_version ON laboratory_labreportversion;
DROP TRIGGER laboratory_guard_report_identity ON laboratory_labreport;
DROP FUNCTION laboratory_check_report_invalidation();
DROP FUNCTION laboratory_guard_report_artifact();
DROP FUNCTION laboratory_report_version_sealed();
DROP FUNCTION laboratory_guard_report_result();
DROP FUNCTION laboratory_guard_report_version();
DROP FUNCTION laboratory_guard_report_identity();
DROP FUNCTION laboratory_report_eligible(uuid);
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0015_report_foundation")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
