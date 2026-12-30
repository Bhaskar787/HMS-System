from datetime import timedelta
from decimal import Decimal

from django.db.models import Sum
from django.utils import timezone

from .models import InventoryItem, StockLedger


def stock_on_hand(facility, *, store=None, item=None, include_expired: bool = False) -> list[dict]:
    """Derive current batch-level stock balances purely by summing immutable StockLedger rows."""
    qs = StockLedger.objects.filter(facility=facility)
    if store is not None:
        qs = qs.filter(store=store)
    if item is not None:
        qs = qs.filter(item=item)
    if not include_expired:
        today = timezone.localdate()
        qs = qs.filter(batch__expiry_date__isnull=True) | qs.filter(batch__expiry_date__gte=today)

    rows = (
        qs.values(
            "store_id",
            "store__code",
            "store__name",
            "item_id",
            "item__sku",
            "item__name",
            "item__issue_unit",
            "item__reorder_level",
            "batch_id",
            "batch__batch_no",
            "batch__expiry_date",
            "batch__mrp",
            "batch__unit_cost",
        )
        .annotate(qty_on_hand=Sum("qty_delta"))
        .filter(qty_on_hand__gt=0)
        .order_by("batch__expiry_date", "item__name", "batch__batch_no")
    )
    return [
        {
            "store_id": str(r["store_id"]),
            "store_code": r["store__code"],
            "store_name": r["store__name"],
            "item_id": str(r["item_id"]),
            "sku": r["item__sku"],
            "item_name": r["item__name"],
            "issue_unit": r["item__issue_unit"],
            "reorder_level": str(r["item__reorder_level"]),
            "batch_id": str(r["batch_id"]),
            "batch_no": r["batch__batch_no"],
            "expiry_date": r["batch__expiry_date"].isoformat() if r["batch__expiry_date"] else None,
            "mrp": str(r["batch__mrp"]),
            "unit_cost": str(r["batch__unit_cost"]),
            "qty_on_hand": str(r["qty_on_hand"]),
        }
        for r in rows
    ]


def reorder_alerts(facility) -> list[dict]:
    totals: dict[str, Decimal] = {}
    for row in stock_on_hand(facility, include_expired=False):
        totals[row["item_id"]] = totals.get(row["item_id"], Decimal("0")) + Decimal(row["qty_on_hand"])

    alerts = []
    for item in InventoryItem.objects.filter(facility=facility, is_active=True, reorder_level__gt=0):
        current = totals.get(str(item.id), Decimal("0.00"))
        if current <= item.reorder_level:
            alerts.append(
                {
                    "item_id": str(item.id),
                    "sku": item.sku,
                    "name": item.name,
                    "abc_class": item.abc_class,
                    "ved_class": item.ved_class,
                    "qty_on_hand": str(current),
                    "reorder_level": str(item.reorder_level),
                    "min_level": str(item.min_level),
                    "max_level": str(item.max_level),
                }
            )
    return alerts


def near_expiry_batches(facility, *, days: int = 90) -> list[dict]:
    today = timezone.localdate()
    cutoff = today + timedelta(days=days)
    return [
        row
        for row in stock_on_hand(facility, include_expired=True)
        if row["expiry_date"] is not None and row["expiry_date"] <= cutoff.isoformat()
    ]


def trace_batch_recall(facility, batch_no: str) -> list[dict]:
    entries = (
        StockLedger.objects.filter(facility=facility, batch__batch_no=batch_no)
        .select_related("store", "item", "batch", "created_by")
        .order_by("created_at", "id")
    )
    return [
        {
            "id": str(e.id),
            "store_code": e.store.code,
            "sku": e.item.sku,
            "item_name": e.item.name,
            "batch_no": e.batch.batch_no,
            "movement_type": e.movement_type,
            "qty_delta": str(e.qty_delta),
            "reference_type": e.reference_type,
            "reference_id": e.reference_id,
            "reason": e.reason,
            "actor": e.created_by.username if e.created_by_id else None,
            "created_at": e.created_at.isoformat(),
        }
        for e in entries
    ]
