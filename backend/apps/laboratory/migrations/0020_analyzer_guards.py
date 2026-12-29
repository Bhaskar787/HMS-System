"""Protect approved analyzer profiles and durable transport evidence."""
from django.db import migrations

SQL = """
CREATE FUNCTION laboratory_analyzer_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Analyzer evidence is immutable' USING ERRCODE = '23514';
END;
$$;

CREATE TRIGGER laboratory_analyzer_profile_immutable
BEFORE UPDATE OR DELETE ON laboratory_labinstrumentprofile
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_append_only();
CREATE TRIGGER laboratory_analyzer_approval_immutable
BEFORE UPDATE OR DELETE ON laboratory_labinstrumentapproval
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_append_only();
CREATE TRIGGER laboratory_analyzer_message_immutable
BEFORE UPDATE OR DELETE ON laboratory_labanalyzermessage
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_append_only();
CREATE TRIGGER laboratory_analyzer_event_immutable
BEFORE UPDATE OR DELETE ON laboratory_labanalyzerintakeevent
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_append_only();

CREATE FUNCTION laboratory_analyzer_guard_instrument() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Analyzer identity must be retained' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'UPDATE' AND (NEW.facility_id, NEW.department_id, NEW.code)
       IS DISTINCT FROM (OLD.facility_id, OLD.department_id, OLD.code) THEN
        RAISE EXCEPTION 'Analyzer scope is immutable' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM core_department d
                   WHERE d.id = NEW.department_id AND d.facility_id = NEW.facility_id)
       OR (NEW.active_profile_id IS NOT NULL AND NOT EXISTS (
           SELECT 1 FROM laboratory_labinstrumentprofile p
           JOIN laboratory_labinstrumentapproval a ON a.profile_id = p.id
           WHERE p.id = NEW.active_profile_id AND p.instrument_id = NEW.id
       )) THEN
        RAISE EXCEPTION 'Analyzer scope or active profile is invalid' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER laboratory_analyzer_instrument_guard
BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labinstrument
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_guard_instrument();

CREATE FUNCTION laboratory_analyzer_guard_approval() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.created_by_id IS NULL OR NEW.created_by_id IS DISTINCT FROM NEW.updated_by_id
       OR NOT EXISTS (
           SELECT 1 FROM laboratory_labinstrumentprofile p
           JOIN identity_practitionerprofile pr ON pr.id = NEW.practitioner_id
           JOIN identity_staffprofile s ON s.id = pr.staff_id
           JOIN laboratory_labinstrument i ON i.id = p.instrument_id AND i.facility_id = s.facility_id
           WHERE p.id = NEW.profile_id AND s.user_id = NEW.created_by_id AND pr.council = 'NMC'
             AND NOT (p.contributors @> jsonb_build_array(NEW.created_by_id))
       ) THEN
        RAISE EXCEPTION 'Independent analyzer approval is required' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER laboratory_analyzer_approval_guard
BEFORE INSERT ON laboratory_labinstrumentapproval
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_guard_approval();

CREATE FUNCTION laboratory_analyzer_guard_credential() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Analyzer credential history must be retained' USING ERRCODE = '23514';
    END IF;
    IF (NEW.id, NEW.instrument_id, NEW.secret_digest, NEW.created_at, NEW.created_by_id)
       IS DISTINCT FROM (OLD.id, OLD.instrument_id, OLD.secret_digest, OLD.created_at, OLD.created_by_id)
       OR OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL OR NEW.revoked_at < NEW.created_at
       OR NEW.revoked_by_id IS DISTINCT FROM NEW.updated_by_id THEN
        RAISE EXCEPTION 'Analyzer credentials only support revocation' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER laboratory_analyzer_credential_guard
BEFORE UPDATE OR DELETE ON laboratory_labinstrumentcredential
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_guard_credential();

CREATE FUNCTION laboratory_analyzer_guard_message() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM laboratory_labinstrument i
        JOIN laboratory_labinstrumentprofile p ON p.id = i.active_profile_id AND p.instrument_id = i.id
        JOIN laboratory_labinstrumentapproval a ON a.profile_id = p.id
        JOIN laboratory_labinstrumentcredential c ON c.id = NEW.credential_id AND c.instrument_id = i.id
        WHERE i.id = NEW.instrument_id AND i.status = 'active' AND p.id = NEW.profile_id
          AND c.revoked_at IS NULL AND NEW.payload_size <= p.max_payload_bytes
    ) OR (NEW.conflicts_with_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM laboratory_labanalyzermessage m
        WHERE m.id = NEW.conflicts_with_id AND m.instrument_id = NEW.instrument_id
          AND m.external_id = NEW.external_id AND m.conflicts_with_id IS NULL AND m.content_hash <> NEW.content_hash
    )) THEN
        RAISE EXCEPTION 'Analyzer receipt scope is invalid' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER laboratory_analyzer_message_guard
BEFORE INSERT ON laboratory_labanalyzermessage
FOR EACH ROW EXECUTE FUNCTION laboratory_analyzer_guard_message();
"""

REVERSE = """
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM laboratory_labinstrument) THEN
        RAISE EXCEPTION 'Analyzer configuration and transport history must be retained' USING ERRCODE = '23514';
    END IF;
END;
$$;
DROP TRIGGER laboratory_analyzer_message_guard ON laboratory_labanalyzermessage;
DROP TRIGGER laboratory_analyzer_credential_guard ON laboratory_labinstrumentcredential;
DROP TRIGGER laboratory_analyzer_approval_guard ON laboratory_labinstrumentapproval;
DROP TRIGGER laboratory_analyzer_instrument_guard ON laboratory_labinstrument;
DROP TRIGGER laboratory_analyzer_event_immutable ON laboratory_labanalyzerintakeevent;
DROP TRIGGER laboratory_analyzer_message_immutable ON laboratory_labanalyzermessage;
DROP TRIGGER laboratory_analyzer_approval_immutable ON laboratory_labinstrumentapproval;
DROP TRIGGER laboratory_analyzer_profile_immutable ON laboratory_labinstrumentprofile;
DROP FUNCTION laboratory_analyzer_guard_message();
DROP FUNCTION laboratory_analyzer_guard_credential();
DROP FUNCTION laboratory_analyzer_guard_approval();
DROP FUNCTION laboratory_analyzer_guard_instrument();
DROP FUNCTION laboratory_analyzer_append_only();
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0019_analyzer_foundation")]
    operations = [migrations.RunSQL(SQL, REVERSE)]
