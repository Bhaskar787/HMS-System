from django.db import migrations

CHILD_TABLES = (
    "laboratory_labpanelmember",
    "laboratory_labparameter",
    "laboratory_labspecimenrequirement",
    "laboratory_labreferencerule",
)
MASTER_TABLES = ("laboratory_labcategory", "laboratory_labunit", "laboratory_labtest")
LIFECYCLE_SQL = """
CREATE FUNCTION laboratory_guard_version() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    facility_key bigint;
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.published_at IS NOT NULL THEN
            RAISE EXCEPTION 'Published laboratory versions cannot be deleted' USING ERRCODE = '23514';
        END IF;
        RETURN OLD;
    END IF;
    IF TG_OP = 'UPDATE' THEN
        IF OLD.test_id IS DISTINCT FROM NEW.test_id OR OLD.number IS DISTINCT FROM NEW.number THEN
            RAISE EXCEPTION 'Laboratory version identity is immutable' USING ERRCODE = '23514';
        END IF;
        IF OLD.published_at IS NOT NULL AND (
            OLD.retired_at IS NOT NULL OR NEW.retired_at IS NULL
            OR NEW.effective_until IS NULL
            OR (OLD.effective_until IS NOT NULL AND NEW.effective_until >= OLD.effective_until)
            OR NEW.revision <> OLD.revision + 1
            OR (to_jsonb(OLD) - ARRAY['retired_at','retired_by_id','retirement_reason',
                                      'effective_until','revision','updated_at','updated_by_id'])
                IS DISTINCT FROM
               (to_jsonb(NEW) - ARRAY['retired_at','retired_by_id','retirement_reason',
                                      'effective_until','revision','updated_at','updated_by_id'])
        ) THEN
            RAISE EXCEPTION 'Published laboratory definitions are immutable' USING ERRCODE = '23514';
        END IF;
    END IF;
    SELECT facility_id INTO facility_key FROM laboratory_labtest WHERE id = NEW.test_id;
    IF NOT EXISTS (SELECT 1 FROM laboratory_labcategory WHERE id = NEW.category_id AND facility_id = facility_key)
       OR NOT EXISTS (SELECT 1 FROM core_department WHERE id = NEW.department_id AND facility_id = facility_key) THEN
        RAISE EXCEPTION 'Laboratory definition crosses facility scope' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER laboratory_guard_version BEFORE INSERT OR UPDATE OR DELETE ON laboratory_labtestversion
FOR EACH ROW EXECUTE FUNCTION laboratory_guard_version();

CREATE FUNCTION laboratory_guard_catalogue_master() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' OR TG_TABLE_NAME = 'laboratory_labtest' THEN
        RAISE EXCEPTION 'Laboratory master identities are permanent' USING ERRCODE = '23514';
    END IF;
    IF OLD.code IS DISTINCT FROM NEW.code OR OLD.facility_id IS DISTINCT FROM NEW.facility_id
       OR OLD.id IS DISTINCT FROM NEW.id OR NEW.revision <> OLD.revision + 1 THEN
        RAISE EXCEPTION 'Laboratory master identity and revision are protected' USING ERRCODE = '23514';
    END IF;
    IF (TG_TABLE_NAME = 'laboratory_labcategory' AND EXISTS (
        SELECT 1 FROM laboratory_labtestversion WHERE category_id = OLD.id
    )) OR (TG_TABLE_NAME = 'laboratory_labunit' AND EXISTS (
        SELECT 1 FROM laboratory_labparameter WHERE unit_id = OLD.id
    )) THEN
        RAISE EXCEPTION 'Referenced laboratory masters are immutable' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION laboratory_guard_version_child() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    parent_version uuid;
    publication timestamptz;
    lab_department bigint;
    facility_key bigint;
    test_kind varchar;
    test_key uuid;
BEGIN
    IF TG_OP = 'DELETE' THEN
        parent_version := OLD.version_id;
    ELSE
        parent_version := NEW.version_id;
    END IF;
    IF TG_OP = 'UPDATE' AND OLD.version_id IS DISTINCT FROM NEW.version_id THEN
        RAISE EXCEPTION 'Laboratory definition child cannot move between versions' USING ERRCODE = '23514';
    END IF;
    SELECT v.published_at, v.department_id, t.facility_id, t.kind, t.id
        INTO publication, lab_department, facility_key, test_kind, test_key
    FROM laboratory_labtestversion v JOIN laboratory_labtest t ON t.id = v.test_id
    WHERE v.id = parent_version FOR UPDATE OF v;
    IF publication IS NOT NULL THEN
        RAISE EXCEPTION 'Published laboratory definition children are immutable' USING ERRCODE = '23514';
    END IF;
    IF TG_OP = 'DELETE' THEN
        RETURN OLD;
    END IF;
    IF TG_TABLE_NAME = 'laboratory_labpanelmember' THEN
        IF test_kind <> 'panel' OR NOT EXISTS (
            SELECT 1 FROM laboratory_labtestversion v JOIN laboratory_labtest t ON t.id = v.test_id
            WHERE v.id = NEW.member_version_id AND t.kind = 'single' AND t.id <> test_key
                  AND t.facility_id = facility_key AND v.department_id = lab_department AND v.published_at IS NOT NULL
        ) THEN
            RAISE EXCEPTION 'Invalid laboratory panel member scope or definition' USING ERRCODE = '23514';
        END IF;
    ELSIF test_kind <> 'single' THEN
        RAISE EXCEPTION 'Individual laboratory definitions cannot belong to a panel' USING ERRCODE = '23514';
    ELSIF TG_TABLE_NAME = 'laboratory_labparameter' THEN
        IF NEW.unit_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM laboratory_labunit WHERE id = NEW.unit_id AND facility_id = facility_key
        ) THEN
            RAISE EXCEPTION 'Laboratory unit crosses facility scope' USING ERRCODE = '23514';
        END IF;
    ELSIF TG_TABLE_NAME = 'laboratory_labreferencerule' THEN
        IF NOT EXISTS (
            SELECT 1 FROM laboratory_labparameter
            WHERE id = NEW.parameter_id AND version_id = parent_version AND unit_id IS NOT DISTINCT FROM NEW.unit_id
        ) OR NOT EXISTS (
            SELECT 1 FROM laboratory_labspecimenrequirement
            WHERE id = NEW.specimen_id AND version_id = parent_version AND method = NEW.method
        ) THEN
            RAISE EXCEPTION 'Laboratory reference rule crosses definition scope' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
"""


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0001_initial")]
    operations = [
        migrations.RunSQL(
            LIFECYCLE_SQL,
            reverse_sql="""
                DROP TRIGGER laboratory_guard_version ON laboratory_labtestversion;
                DROP FUNCTION laboratory_guard_version();
                DROP FUNCTION laboratory_guard_catalogue_master();
                DROP FUNCTION laboratory_guard_version_child();
            """,
        ),
        *[
            migrations.RunSQL(
                f"""CREATE TRIGGER laboratory_guard_catalogue_master BEFORE UPDATE OR DELETE ON {table}
                    FOR EACH ROW EXECUTE FUNCTION laboratory_guard_catalogue_master();""",
                reverse_sql=f"DROP TRIGGER laboratory_guard_catalogue_master ON {table};",
            )
            for table in MASTER_TABLES
        ],
        *[
            migrations.RunSQL(
                f"""CREATE TRIGGER laboratory_guard_version_child BEFORE INSERT OR UPDATE OR DELETE ON {table}
                    FOR EACH ROW EXECUTE FUNCTION laboratory_guard_version_child();""",
                reverse_sql=f"DROP TRIGGER laboratory_guard_version_child ON {table};",
            )
            for table in CHILD_TABLES
        ],
    ]
