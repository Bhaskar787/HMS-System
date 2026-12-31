"""Batches received before this change hold cost and MRP per purchase unit (box), while stock is
counted in issue units (tablets). Recalculate them from the latest GRN line, which keeps the
amounts as printed. Ledger rows are append-only and stay as they were written."""
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from django.db import migrations

CENT = Decimal("0.01")


def _latest_lines(apps):
    Batch = apps.get_model("stores", "StockBatch")
    Line = apps.get_model("stores", "GoodsReceiptLine")
    for batch in Batch.objects.exclude(item__conversion_factor=1).select_related("item").iterator():
        line = Line.objects.filter(batch_id=batch.pk).order_by("-created_at").first()
        if line is not None:
            yield Batch, batch, line


def to_issue_unit(apps, schema_editor):
    for Batch, batch, line in _latest_lines(apps):
        factor = batch.item.conversion_factor
        Batch.objects.filter(pk=batch.pk).update(
            mrp=(line.mrp / factor).quantize(CENT, rounding=ROUND_DOWN),
            unit_cost=(line.unit_cost / factor).quantize(CENT, rounding=ROUND_HALF_UP),
        )


def to_purchase_unit(apps, schema_editor):
    for Batch, batch, line in _latest_lines(apps):
        Batch.objects.filter(pk=batch.pk).update(mrp=line.mrp, unit_cost=line.unit_cost)


class Migration(migrations.Migration):
    dependencies = [("stores", "0003_document_numbers_per_facility")]
    operations = [migrations.RunPython(to_issue_unit, to_purchase_unit)]
