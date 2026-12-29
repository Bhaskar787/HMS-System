from importlib import import_module

from django.db import migrations


prior = import_module("apps.laboratory.migrations.0004_order_guards").SQL


def prior_function(name):
    start = f"CREATE FUNCTION {name}()"
    return prior[prior.index(start):].split("CREATE TRIGGER", 1)[0].replace(
        "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


old_order = prior_function("laboratory_guard_order")
old_receipt = prior_function("laboratory_guard_command_receipt")

# Extend the checkpoint guards without altering their issuance, cancellation or
# receipt rules. Drop these extensions before reversing the schema migration.
order_guard = old_order.replace(
    "    ELSIF (to_jsonb(OLD)",
    """
    ELSIF NEW.status = 'in_progress' THEN
        IF OLD.status NOT IN ('submitted','in_progress')
           OR NEW.revision <> OLD.revision + 1
           OR NOT EXISTS (SELECT 1 FROM laboratory_labspecimen WHERE order_id = OLD.id)
           OR (to_jsonb(OLD) - ARRAY['status','revision','updated_at','updated_by_id'])
                IS DISTINCT FROM
              (to_jsonb(NEW) - ARRAY['status','revision','updated_at','updated_by_id']) THEN
            RAISE EXCEPTION 'Invalid laboratory collection progress' USING ERRCODE = '23514';
        END IF;
    ELSIF EXISTS (SELECT 1 FROM laboratory_labspecimen WHERE order_id = OLD.id)
        OR (to_jsonb(OLD)""",
)
receipt_guard = old_receipt.replace(
    "    RETURN NEW;",
    """
    IF NEW.specimen_event_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM laboratory_labspecimenevent e JOIN laboratory_labspecimen s ON s.id = e.specimen_id
        WHERE e.id = NEW.specimen_event_id AND s.order_id = NEW.order_id AND e.actor_id = NEW.actor_id
              AND e.kind = CASE NEW.command
                WHEN 'collect' THEN 'collected'
                WHEN 'label' THEN 'label_issued'
                WHEN 'reprint' THEN 'label_reprinted'
              END
    ) THEN
        RAISE EXCEPTION 'Invalid laboratory specimen command receipt' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;""",
)

GUARDS = """
CREATE FUNCTION laboratory_guard_specimen() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    lab_order laboratory_laborder%ROWTYPE;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Collected specimens are retained' USING ERRCODE = '23514';
    ELSIF TG_OP = 'UPDATE' THEN
        IF NEW.revision <> OLD.revision + 1
           OR (to_jsonb(OLD) - ARRAY['revision','updated_at','updated_by_id'])
                IS DISTINCT FROM
              (to_jsonb(NEW) - ARRAY['revision','updated_at','updated_by_id']) THEN
            RAISE EXCEPTION 'Collected specimen identity is immutable' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    SELECT * INTO lab_order FROM laboratory_laborder WHERE id = NEW.order_id FOR UPDATE;
    IF lab_order.id IS NULL OR lab_order.status NOT IN ('submitted','in_progress')
       OR NEW.collection_department_id <> lab_order.requesting_department_id
       OR NEW.revision <> 1 OR NEW.collected_at < lab_order.requested_at
       OR NOT EXISTS (
           SELECT 1 FROM identity_practitionerprofile p JOIN identity_staffprofile s ON s.id = p.staff_id
           WHERE p.id = NEW.collector_id AND s.facility_id = lab_order.facility_id
                 AND s.user_id = NEW.created_by_id AND p.council = 'NNC'
       ) THEN
        RAISE EXCEPTION 'Invalid laboratory specimen identity or scope' USING ERRCODE = '23514';
    END IF;
    PERFORM id FROM patients_patient WHERE id = lab_order.patient_id AND status = 'active'
                                     AND NOT is_restricted FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Laboratory specimen patient is unavailable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_specimen BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labspecimen
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_specimen();

CREATE FUNCTION laboratory_guard_specimen_assignment() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    sample laboratory_labspecimen%ROWTYPE;
    group_code varchar;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Collected specimen assignments are immutable' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO sample FROM laboratory_labspecimen WHERE id = NEW.specimen_id FOR UPDATE;
    SELECT r.sharing_group INTO group_code
    FROM laboratory_labspecimenrequirement r
    JOIN laboratory_laborderedtest t ON t.test_version_id = r.version_id
    WHERE r.id = NEW.requirement_id AND t.id = NEW.ordered_test_id
          AND t.order_id = sample.order_id AND t.kind = 'test'
          AND r.specimen_type = sample.specimen_type AND r.container_type = sample.container_type;
    IF group_code IS NULL
       OR EXISTS (SELECT 1 FROM laboratory_labspecimenevent WHERE specimen_id = sample.id)
       OR EXISTS (
           SELECT 1 FROM laboratory_labspecimenassignment a
           JOIN laboratory_labspecimenrequirement r ON r.id = a.requirement_id
           WHERE a.specimen_id = sample.id AND (group_code = '' OR r.sharing_group <> group_code)
       ) THEN
        RAISE EXCEPTION 'Specimen assignment violates pinned scope or compatibility' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_specimen_assignment BEFORE INSERT OR UPDATE OR DELETE
ON laboratory_labspecimenassignment FOR EACH ROW EXECUTE FUNCTION laboratory_guard_specimen_assignment();

CREATE FUNCTION laboratory_guard_specimen_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    sample laboratory_labspecimen%ROWTYPE;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Specimen event history is immutable' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO sample FROM laboratory_labspecimen WHERE id = NEW.specimen_id FOR UPDATE;
    IF sample.id IS NULL OR NEW.sequence <> sample.revision OR NEW.occurred_at < sample.collected_at
       OR (NEW.kind = 'collected' AND (
            NEW.actor_id IS DISTINCT FROM sample.created_by_id OR NEW.occurred_at <> sample.collected_at
       )) OR (NEW.kind = 'label_reprinted' AND NOT EXISTS (
            SELECT 1 FROM laboratory_labspecimenevent WHERE specimen_id = sample.id AND kind = 'label_issued'
       )) THEN
        RAISE EXCEPTION 'Invalid specimen event sequence or identity' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_specimen_event BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labspecimenevent
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_specimen_event();

CREATE FUNCTION laboratory_check_completed_specimen_write() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM laboratory_labspecimenassignment WHERE specimen_id = NEW.id)
       OR NOT EXISTS (SELECT 1 FROM laboratory_laborder WHERE id = NEW.order_id AND status = 'in_progress')
       OR NOT EXISTS (
           SELECT 1 FROM laboratory_labspecimenevent e
           JOIN laboratory_labcommandreceipt r ON r.specimen_event_id = e.id
           WHERE e.specimen_id = NEW.id AND e.sequence = NEW.revision
       ) THEN
        RAISE EXCEPTION 'A specimen write requires assignments, order progress and an event receipt'
            USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END;
$$;

CREATE CONSTRAINT TRIGGER laboratory_check_completed_specimen_write AFTER INSERT OR UPDATE ON laboratory_labspecimen
DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION laboratory_check_completed_specimen_write();

CREATE FUNCTION laboratory_guard_specimen_patient_merge() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'merged' AND (OLD.status <> 'merged' OR OLD.merged_into_id IS DISTINCT FROM NEW.merged_into_id) THEN
        PERFORM id FROM patients_patient WHERE id = NEW.merged_into_id FOR SHARE;
        IF EXISTS (
            SELECT 1 FROM laboratory_labspecimen s JOIN laboratory_laborder o ON o.id = s.order_id
            WHERE o.patient_id IN (OLD.id, NEW.merged_into_id)
        ) THEN
            RAISE EXCEPTION 'Collected laboratory specimens block patient merge' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_specimen_patient_merge BEFORE UPDATE OF status, merged_into_id ON patients_patient
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_specimen_patient_merge();
"""

REVERSE = """
DROP TRIGGER laboratory_guard_specimen_patient_merge ON patients_patient;
DROP TRIGGER laboratory_check_completed_specimen_write ON laboratory_labspecimen;
DROP TRIGGER laboratory_guard_specimen_event ON laboratory_labspecimenevent;
DROP TRIGGER laboratory_guard_specimen_assignment ON laboratory_labspecimenassignment;
DROP TRIGGER laboratory_guard_specimen ON laboratory_labspecimen;
DROP FUNCTION laboratory_guard_specimen_patient_merge();
DROP FUNCTION laboratory_check_completed_specimen_write();
DROP FUNCTION laboratory_guard_specimen_event();
DROP FUNCTION laboratory_guard_specimen_assignment();
DROP FUNCTION laboratory_guard_specimen();
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0005_specimen_collection")]
    operations = [migrations.RunSQL(GUARDS + order_guard + receipt_guard, REVERSE + old_order + old_receipt)]
