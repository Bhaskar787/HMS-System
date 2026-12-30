from django.db import migrations

SQL = """
CREATE FUNCTION laboratory_guard_order() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    facility_code varchar;
    sequence_text text;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Issued laboratory orders are retained' USING ERRCODE = '23514';
    ELSIF TG_OP = 'INSERT' THEN
        SELECT code INTO facility_code FROM core_facility WHERE id = NEW.facility_id FOR SHARE;
        sequence_text := NEW.accession_sequence::text;
        IF facility_code !~ '^[A-Z0-9][A-Z0-9_-]{0,9}$'
           OR NEW.accession <> 'LIS-' || facility_code || '-' ||
                lpad(sequence_text, greatest(8, length(sequence_text)), '0')
           OR NEW.status <> 'submitted'
           OR NOT EXISTS (
                SELECT 1 FROM patients_patient p JOIN portal_patientaccount a ON a.patient_id = p.id
                JOIN portal_syntheticportalprovenance proof ON proof.account_id = a.id
                WHERE p.id = NEW.patient_id AND p.registered_facility_id = NEW.facility_id
                      AND proof.id = NEW.synthetic_provenance_id
           ) OR NOT EXISTS (
                SELECT 1 FROM core_department
                WHERE id = NEW.requesting_department_id AND facility_id = NEW.facility_id
           ) OR NOT EXISTS (
                SELECT 1 FROM core_department
                WHERE id = NEW.performing_department_id AND facility_id = NEW.facility_id
           ) OR NOT EXISTS (
                SELECT 1 FROM identity_practitionerprofile pp JOIN identity_staffprofile staff ON staff.id = pp.staff_id
                WHERE pp.id = NEW.ordering_practitioner_id AND staff.user_id = NEW.placed_by_id
                      AND staff.facility_id = NEW.facility_id
           ) THEN
            RAISE EXCEPTION 'Laboratory order identity or scope is invalid' USING ERRCODE = '23514';
        END IF;
    ELSIF (to_jsonb(OLD) - ARRAY['status','revision','cancellation_reason','cancellation_requested_at',
                                'cancellation_requested_by_id','cancelled_at','cancelled_by_id','updated_at','updated_by_id'])
              IS DISTINCT FROM
          (to_jsonb(NEW) - ARRAY['status','revision','cancellation_reason','cancellation_requested_at',
                                'cancellation_requested_by_id','cancelled_at','cancelled_by_id','updated_at','updated_by_id'])
          OR NOT (
              (OLD.status = 'submitted' AND NEW.status = 'cancellation_requested'
               AND NEW.cancellation_requested_by_id = NEW.placed_by_id
               AND NEW.cancellation_requested_at >= NEW.requested_at
               AND NEW.cancellation_reason IN ('no_longer_needed','entered_in_error','duplicate_request'))
              OR (OLD.status = 'cancellation_requested' AND NEW.status = 'cancelled'
                  AND NEW.cancellation_requested_at = OLD.cancellation_requested_at
                  AND NEW.cancellation_requested_by_id = OLD.cancellation_requested_by_id
                  AND NEW.cancellation_reason = OLD.cancellation_reason
                  AND NEW.cancelled_by_id <> NEW.cancellation_requested_by_id
                  AND NEW.cancelled_at >= NEW.cancellation_requested_at)
          )
          OR NEW.revision <> OLD.revision + 1 THEN
        RAISE EXCEPTION 'Laboratory order identity and lifecycle history are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_order BEFORE INSERT OR UPDATE OR DELETE ON laboratory_laborder
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_order();

CREATE FUNCTION laboratory_guard_order_item() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    lab_order laboratory_laborder%ROWTYPE;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Issued laboratory order lines are immutable' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO lab_order FROM laboratory_laborder WHERE id = NEW.order_id FOR UPDATE;
    IF lab_order.id IS NULL OR lab_order.status <> 'submitted'
       OR EXISTS (SELECT 1 FROM laboratory_labcommandreceipt WHERE order_id = NEW.order_id)
       OR NOT EXISTS (
            SELECT 1 FROM laboratory_labtestversion v JOIN laboratory_labtest t ON t.id = v.test_id
            WHERE v.id = NEW.test_version_id AND v.published_at IS NOT NULL
                  AND t.facility_id = lab_order.facility_id AND v.department_id = lab_order.performing_department_id
                  AND t.kind = CASE WHEN NEW.kind = 'panel' THEN 'panel' ELSE 'single' END
       ) OR (NEW.parent_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM laboratory_laborderedtest parent
            JOIN laboratory_labpanelmember member ON member.version_id = parent.test_version_id
            WHERE parent.id = NEW.parent_id AND parent.order_id = NEW.order_id AND parent.kind = 'panel'
                  AND parent.position < NEW.position AND member.id = NEW.panel_member_id
                  AND member.member_version_id = NEW.test_version_id
       )) THEN
        RAISE EXCEPTION 'Laboratory order line violates pinned order scope' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_order_item BEFORE INSERT OR UPDATE OR DELETE ON laboratory_laborderedtest
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_order_item();

CREATE FUNCTION laboratory_guard_command_receipt() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Laboratory command receipts are immutable' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM laboratory_laborder
        WHERE id = NEW.order_id AND facility_id = NEW.facility_id
    ) THEN
        RAISE EXCEPTION 'Laboratory command receipt violates facility scope' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_command_receipt BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labcommandreceipt
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_command_receipt();

CREATE FUNCTION laboratory_guard_accession_scope() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.code IS DISTINCT FROM OLD.code AND EXISTS (
        SELECT 1 FROM laboratory_laborder WHERE facility_id = OLD.id
    ) THEN
        RAISE EXCEPTION 'Facility code is in use by issued laboratory accessions' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_accession_scope BEFORE UPDATE OF code ON core_facility
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_accession_scope();
"""

REVERSE = """
DROP TRIGGER laboratory_guard_accession_scope ON core_facility;
DROP TRIGGER laboratory_guard_command_receipt ON laboratory_labcommandreceipt;
DROP TRIGGER laboratory_guard_order_item ON laboratory_laborderedtest;
DROP TRIGGER laboratory_guard_order ON laboratory_laborder;
DROP FUNCTION laboratory_guard_accession_scope();
DROP FUNCTION laboratory_guard_command_receipt();
DROP FUNCTION laboratory_guard_order_item();
DROP FUNCTION laboratory_guard_order();
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0003_order_foundation")]
    operations = [migrations.RunSQL(SQL, reverse_sql=REVERSE)]
