"""Let a culture or histopathology result be followed by a later one.

The laboratory allowed a new result only after a return or a specimen invalidation. A culture is
reported first as preliminary and later as final, and an authorized histopathology report can need
an amendment. For those tests only, a new result may follow an authorized one. The authorized
result, and any report made from it, stays current until its follow-up is authorized too.
Every other laboratory test keeps the earlier rules unchanged.
"""
from importlib import import_module

from django.db import migrations

prior = import_module("apps.laboratory.migrations.0012_review_guards")


def replaced(text, old, new):
    if text.count(old) != 1:
        raise ValueError("The guard being extended has changed.")
    return text.replace(old, new)


start = prior.FORWARD.index("CREATE FUNCTION laboratory_review_integrity")
OLD_INTEGRITY = prior.FORWARD[start:prior.FORWARD.index("CREATE FUNCTION laboratory_guard_review_decision", start)].replace(
    "CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)

INTEGRITY = replaced(
    OLD_INTEGRITY, "newer.ordered_test_id = i.id AND newer.number > r.number",
    "newer.ordered_test_id = i.id AND newer.number > r.number\n"
    "                AND (newer.follow_up = '' OR newer.state = 'authorized')")

RESULT_GUARD = replaced(
    prior.RESULT_GUARD, "AND (invalidated_by_id IS NOT NULL OR state = 'returned')",
    "AND (invalidated_by_id IS NOT NULL OR state = 'returned' OR (state = 'authorized' AND NEW.follow_up <> ''))")
RESULT_GUARD = replaced(
    RESULT_GUARD, "        IF NEW.supersedes_id IS DISTINCT FROM (",
    """        IF (NEW.follow_up <> '') IS DISTINCT FROM (EXISTS (
            SELECT 1 FROM laboratory_labresultset WHERE ordered_test_id = NEW.ordered_test_id
              AND state = 'authorized' AND invalidated_by_id IS NULL
        )) OR (NEW.follow_up <> '' AND NOT EXISTS (
            SELECT 1 FROM laboratory_labtestversion v JOIN laboratory_labtest t ON t.id = v.test_id
            WHERE v.id = NEW.test_version_id AND t.specialty <> ''
        )) THEN
            RAISE EXCEPTION 'Only a culture or histopathology result may follow an authorized one' USING ERRCODE = '23514';
        END IF;
        IF NEW.supersedes_id IS DISTINCT FROM (""")

ORDER_GUARD = replaced(
    prior.ORDER_GUARD,
    "ordered_test_id = OLD.id AND state IN ('submitted', 'verified', 'authorized') AND invalidated_by_id IS NULL",
    """ordered_test_id = OLD.id AND invalidated_by_id IS NULL
                        AND (state IN ('submitted', 'verified') OR (state = 'authorized' AND NOT EXISTS (
                            SELECT 1 FROM laboratory_labtestversion v JOIN laboratory_labtest t ON t.id = v.test_id
                            WHERE v.id = OLD.test_version_id AND t.specialty <> '')))""")


class Migration(migrations.Migration):
    dependencies = [("laboratory", "0026_specialist_tests")]
    operations = [migrations.RunSQL(
        INTEGRITY + RESULT_GUARD + ORDER_GUARD, OLD_INTEGRITY + prior.RESULT_GUARD + prior.ORDER_GUARD)]
