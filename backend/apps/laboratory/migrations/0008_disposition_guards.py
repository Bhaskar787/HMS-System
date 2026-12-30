from importlib import import_module

from django.db import migrations

checkpoint = import_module("apps.laboratory.migrations.0006_specimen_guards")


def preceding_function(name, *, constraint_trigger=False):
    trigger = "CREATE CONSTRAINT TRIGGER" if constraint_trigger else "CREATE TRIGGER"
    return checkpoint.GUARDS[checkpoint.GUARDS.index(f"CREATE FUNCTION {name}()"):].split(trigger, 1)[0].replace(
        "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


old_specimen = preceding_function("laboratory_guard_specimen")
old_assignment = preceding_function("laboratory_guard_specimen_assignment")
old_event = preceding_function("laboratory_guard_specimen_event")
old_completion = preceding_function("laboratory_check_completed_specimen_write", constraint_trigger=True)

specimen_guard = old_specimen.replace(
    "ARRAY['revision','updated_at','updated_by_id']",
    "ARRAY['status','revision','updated_at','updated_by_id']",
).replace(
    "    IF lab_order.id IS NULL OR lab_order.status",
    "    IF NEW.status <> 'collected' OR lab_order.id IS NULL OR lab_order.status",
)
assignment_guard = old_assignment.replace(
    """    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Collected specimen assignments are immutable' USING ERRCODE = '23514';
    END IF;""",
    """    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'Collected specimen assignments are retained' USING ERRCODE = '23514';
    ELSIF TG_OP = 'UPDATE' THEN
        IF OLD.deactivated_by_id IS NOT NULL OR NEW.deactivated_by_id IS NULL
           OR (to_jsonb(OLD) - ARRAY['deactivated_by_id','updated_by_id','updated_at'])
               IS DISTINCT FROM (to_jsonb(NEW) - ARRAY['deactivated_by_id','updated_by_id','updated_at'])
           OR NOT EXISTS (
               SELECT 1 FROM laboratory_labspecimenevent e JOIN laboratory_labspecimen s ON s.id = e.specimen_id
               WHERE e.id = NEW.deactivated_by_id AND e.specimen_id = OLD.specimen_id
                     AND e.kind IN ('rejected','invalidated') AND e.new_status = s.status
           ) THEN
            RAISE EXCEPTION 'Only an applicable terminal disposition may deactivate a specimen slot'
                USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;""",
).replace(
    "    IF group_code IS NULL",
    """    IF group_code IS NULL OR sample.status <> 'collected' OR NEW.deactivated_by_id IS NOT NULL
       OR (NEW.replaces_id IS NULL AND EXISTS (
            SELECT 1 FROM laboratory_labspecimenassignment a
            WHERE a.ordered_test_id = NEW.ordered_test_id AND a.requirement_id = NEW.requirement_id
       )) OR (NEW.replaces_id IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM laboratory_labspecimenassignment predecessor
            JOIN laboratory_labspecimenevent recollection ON recollection.specimen_id = predecessor.specimen_id
            WHERE predecessor.id = NEW.replaces_id AND predecessor.ordered_test_id = NEW.ordered_test_id
                  AND predecessor.requirement_id = NEW.requirement_id AND predecessor.deactivated_by_id IS NOT NULL
                  AND recollection.kind = 'recollection_requested'
       ))""",
)

EVENT_GUARD = """
CREATE OR REPLACE FUNCTION laboratory_guard_specimen_event() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    sample laboratory_labspecimen%ROWTYPE;
    previous varchar;
    prior_time timestamptz;
    expected_location bigint;
BEGIN
    IF TG_OP <> 'INSERT' THEN
        RAISE EXCEPTION 'Specimen event history is immutable' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO sample FROM laboratory_labspecimen WHERE id = NEW.specimen_id FOR UPDATE;
    IF NEW.sequence = 1 THEN
        previous := '';
        prior_time := sample.collected_at;
    ELSE
        SELECT COALESCE(NULLIF(new_status, ''), 'collected'), occurred_at INTO previous, prior_time
        FROM laboratory_labspecimenevent WHERE specimen_id = sample.id AND sequence = NEW.sequence - 1;
    END IF;
    IF NEW.kind IN ('collected','label_issued','label_reprinted') THEN
        expected_location := sample.collection_department_id;
    ELSE
        SELECT performing_department_id INTO expected_location FROM laboratory_laborder WHERE id = sample.order_id;
    END IF;
    IF sample.id IS NULL OR NEW.sequence <> sample.revision OR previous IS NULL
       OR NEW.occurred_at < prior_time OR NEW.location_id IS DISTINCT FROM expected_location
       OR NEW.previous_status IS DISTINCT FROM previous OR NEW.new_status IS DISTINCT FROM sample.status
       OR NOT (CASE NEW.kind
             WHEN 'collected' THEN previous = '' AND sample.status = 'collected'
                                  AND NEW.actor_id = sample.created_by_id AND NEW.occurred_at = sample.collected_at
             WHEN 'label_issued' THEN previous = 'collected' AND sample.status = 'collected'
             WHEN 'label_reprinted' THEN previous = 'collected' AND sample.status = 'collected' AND EXISTS (
                SELECT 1 FROM laboratory_labspecimenevent WHERE specimen_id = sample.id AND kind = 'label_issued')
             WHEN 'received' THEN previous = 'collected' AND sample.status = 'received'
             WHEN 'accepted' THEN previous = 'received' AND sample.status = 'accepted'
             WHEN 'rejected' THEN previous = 'received' AND sample.status = 'rejected'
             WHEN 'invalidated' THEN previous = 'accepted' AND sample.status = 'invalidated'
             WHEN 'recollection_requested' THEN previous IN ('rejected','invalidated') AND sample.status = previous
             ELSE FALSE
          END) THEN
        RAISE EXCEPTION 'Invalid specimen event, location or lifecycle transition' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END;
$$;
"""

completion_guard = old_completion.replace(
    "       OR NOT EXISTS (SELECT 1 FROM laboratory_laborder",
    """       OR EXISTS (
           SELECT 1 FROM laboratory_labspecimenassignment a JOIN laboratory_labspecimen s ON s.id = a.specimen_id
           WHERE s.id = NEW.id AND ((s.status IN ('rejected','invalidated')) <> (a.deactivated_by_id IS NOT NULL))
       )
       OR NOT EXISTS (SELECT 1 FROM laboratory_laborder""",
)
receipt_guard = checkpoint.receipt_guard.replace(
    "                WHEN 'reprint' THEN 'label_reprinted'",
    """                WHEN 'reprint' THEN 'label_reprinted'
                WHEN 'receive' THEN 'received'
                WHEN 'accept' THEN 'accepted'
                WHEN 'reject' THEN 'rejected'
                WHEN 'invalidate' THEN 'invalidated'
                WHEN 'recollect' THEN 'recollection_requested'""",
)


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0007_specimen_disposition")]
    operations = [
        migrations.RunSQL(
            specimen_guard + assignment_guard + EVENT_GUARD + completion_guard + receipt_guard,
            checkpoint.receipt_guard + old_completion + old_event + old_assignment + old_specimen,
        ),
    ]
