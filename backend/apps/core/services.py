from django.db import connection

from .errors import NumberingError
from .models import NumberSeries


def next_number(scope: str, series_type: str, fiscal_year: str = "") -> int:
    """Return the next gap-free number for a series.

    The counter row is locked (SELECT ... FOR UPDATE) and incremented inside
    the caller's transaction. If that transaction rolls back, the increment
    rolls back too, so numbers never skip. Database sequences cannot promise
    this, which is why they are not used here.

    The caller MUST already be inside transaction.atomic(), in the same
    transaction that saves the numbered document. Outside one, the increment
    would commit on its own and a later failure would burn a number, so this
    raises instead of silently creating a gap.
    """
    if not connection.in_atomic_block:
        raise NumberingError(
            "next_number() must run inside transaction.atomic(), in the same "
            "transaction that saves the numbered document."
        )
    if not scope or not series_type:
        raise NumberingError("scope and series_type are required.")

    NumberSeries.objects.get_or_create(
        scope=scope, series_type=series_type, fiscal_year=fiscal_year
    )
    series = NumberSeries.objects.select_for_update().get(
        scope=scope, series_type=series_type, fiscal_year=fiscal_year
    )
    series.current_value += 1
    series.save(update_fields=["current_value", "updated_at"])
    return series.current_value