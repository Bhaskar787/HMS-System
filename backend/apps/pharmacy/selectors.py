"""Read-only pharmacy questions, for the pharmacy screens and for other modules."""
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Exists, OuterRef, Q, Sum
from django.utils import timezone

from apps.core.models import FacilityModule
from apps.emr.models import Prescription, PrescriptionItem
from apps.patients.selectors import authorized_patients
from apps.stores.models import InventoryItem, StockLedger, Store
from apps.stores.selectors import near_expiry_batches, stock_on_hand

from .models import ControlledDrugCount, DispenseLine, PrescriptionFulfilment

ZERO = Decimal("0.00")
# Hospital decision, 30 December 2026. The last day itself still counts.
VALID_DAYS = 30
CONTROLLED_VALID_DAYS = 7
FINISHED = [PrescriptionFulfilment.Status.COMPLETED, PrescriptionFulfilment.Status.CLOSED]


def pharmacy_stores(facility):
    return Store.objects.filter(facility=facility, kind=Store.Kind.PHARMACY, is_active=True)


def visible_prescriptions(request, facility):
    """Prescriptions of patients this person may see. A record merged after dispensing
    stays reachable through the surviving patient, so its medicines can still be returned."""
    patients = authorized_patients(request, facility).values("pk")
    return Prescription.objects.filter(encounter__facility=facility).filter(
        Q(encounter__patient__in=patients) | Q(encounter__patient__merged_into__in=patients)
    ).select_related("encounter__patient", "prescriber__staff", "fulfilment").prefetch_related("items")


def valid_until(prescription, controlled: bool) -> date:
    days = CONTROLLED_VALID_DAYS if controlled else VALID_DAYS
    return timezone.localdate(prescription.issued_at) + timedelta(days=days)


def is_expired(prescription) -> bool:
    """No line can be dispensed any more. An ordinary medicine keeps a mixed prescription open."""
    only_controlled = all(row.controlled for row in prescription.items.all())
    return valid_until(prescription, only_controlled) < timezone.localdate()


def unfinished(prescriptions):
    return prescriptions.filter(status=Prescription.Status.ISSUED).exclude(fulfilment__status__in=FINISHED)


def outstanding(prescriptions):
    """Unfinished and not expired: the database form of is_expired()."""
    today = timezone.localdate()
    ordinary = PrescriptionItem.objects.filter(prescription=OuterRef("pk"), controlled=False)
    return unfinished(prescriptions).filter(
        Q(issued_at__date__gte=today - timedelta(days=CONTROLLED_VALID_DAYS))
        | Q(Exists(ordinary), issued_at__date__gte=today - timedelta(days=VALID_DAYS)))


def worklist(request, facility, *, uhid="", state="outstanding", days=7, limit=100):
    rows = visible_prescriptions(request, facility)
    if uhid:
        # The patient is at the desk: show an expired prescription as expired, not as missing.
        rows = rows.filter(Q(encounter__patient__uhid=uhid) | Q(encounter__patient__merged_into__uhid=uhid))
    else:
        rows = rows.filter(issued_at__gte=timezone.now() - timedelta(days=days))
    if state == "outstanding":
        rows = unfinished(rows) if uhid else outstanding(rows)
    return list(rows.order_by("-issued_at", "-pk")[:limit])


def prescription_state(prescription) -> str:
    if prescription.status == Prescription.Status.CANCELLED:
        return "cancelled"
    fulfilment = getattr(prescription, "fulfilment", None)
    if (fulfilment is None or fulfilment.status not in FINISHED) and is_expired(prescription):
        return "expired"
    return fulfilment.status if fulfilment else "waiting"


def line_totals(prescription_ids) -> dict:
    """Per prescription line, in prescribed units: handed out, and returned to be dispensed again."""
    totals = defaultdict(lambda: {"dispensed": ZERO, "restored": ZERO})
    for line in DispenseLine.objects.filter(dispense__prescription_id__in=prescription_ids).prefetch_related("returns"):
        row = totals[line.prescription_item_id]
        row["dispensed"] += line.quantity * line.prescribed_units_each
        row["restored"] += sum((r.quantity for r in line.returns.all() if r.dispense_again), ZERO) * line.prescribed_units_each
    return totals


def remaining_quantity(rx_item, totals) -> Decimal:
    """Never below zero: a sealed pack may have given the patient more than was prescribed."""
    row = totals[rx_item.pk]
    return max(ZERO, Decimal(rx_item.quantity) - row["dispensed"] + row["restored"])


def returned_quantity(line) -> Decimal:
    return sum((row.quantity for row in line.returns.all()), ZERO)


def patient_holds_medicines(prescription) -> bool:
    lines = DispenseLine.objects.filter(dispense__prescription=prescription).prefetch_related("returns")
    return any(returned_quantity(line) < line.quantity for line in lines)


def unresolved_prescriptions(patient_ids):
    """For patient merge: work the pharmacy started, and prescriptions still waiting where
    a pharmacy is in use. The pharmacist finishes them or closes them with a reason."""
    pharmacy_on = FacilityModule.objects.filter(module_id="pharmacy", is_enabled=True).values("facility_id")
    return outstanding(Prescription.objects.filter(encounter__patient_id__in=patient_ids)).filter(
        Q(fulfilment__isnull=False) | Q(encounter__facility_id__in=pharmacy_on)
    )


def catalogue(facility, store, query="", limit=30):
    """Medicines for matching a prescription line, with this store's batches in FEFO order."""
    items = InventoryItem.objects.filter(facility=facility, is_active=True, category=InventoryItem.Category.DRUG)
    if query:
        items = items.filter(Q(name__icontains=query) | Q(generic_name__icontains=query) | Q(sku__icontains=query))
    items = list(items[:limit])
    batches = defaultdict(list)
    for row in stock_on_hand(facility, store=store):
        batches[row["item_id"]].append({key: row[key] for key in ("batch_id", "batch_no", "expiry_date", "mrp", "qty_on_hand")})
    return [{
        "id": str(item.pk), "sku": item.sku, "name": item.name, "generic_name": item.generic_name,
        "issue_unit": item.issue_unit, "is_narcotic": item.is_narcotic, "is_high_alert": item.is_high_alert,
        "is_lasa": item.is_lasa, "batches": batches[str(item.pk)],
    } for item in items]


def expiry_alerts(facility, store=None) -> list[dict]:
    """Pharmacy stock that has expired or will within 30, 60 or 90 days."""
    store_ids = {str(store.pk)} if store else {str(pk) for pk in pharmacy_stores(facility).values_list("pk", flat=True)}
    today = timezone.localdate()
    rows = []
    for row in near_expiry_batches(facility, days=90):
        if row["store_id"] not in store_ids:
            continue
        days = (type(today).fromisoformat(row["expiry_date"]) - today).days
        bucket = "expired" if days < 0 else "30" if days <= 30 else "60" if days <= 60 else "90"
        rows.append({**{k: row[k] for k in ("store_code", "item_id", "sku", "item_name", "issue_unit", "batch_id", "batch_no",
                                           "expiry_date", "qty_on_hand")}, "days_left": days, "bucket": bucket})
    return rows


def controlled_balances(facility) -> list[dict]:
    """Every store holding (or having held) a controlled drug, with its latest count."""
    rows = StockLedger.objects.filter(facility=facility, item__is_narcotic=True).order_by().values(
        "store_id", "store__code", "store__name", "item_id", "item__sku", "item__name", "item__issue_unit",
    ).annotate(balance=Sum("qty_delta")).order_by("store__code", "item__name")
    latest = {
        (row.store_id, row.item_id): row for row in
        ControlledDrugCount.objects.filter(facility=facility).select_related("created_by", "witness")
        .order_by("store_id", "item_id", "-created_at").distinct("store_id", "item_id")
    }
    today = timezone.localdate()
    result = []
    for row in rows:
        count = latest.get((row["store_id"], row["item_id"]))
        result.append({
            "store_id": str(row["store_id"]), "store_code": row["store__code"], "store_name": row["store__name"],
            "item_id": str(row["item_id"]), "sku": row["item__sku"], "item_name": row["item__name"],
            "issue_unit": row["item__issue_unit"], "balance": str(row["balance"]),
            "counted_today": bool(count and count.counted_on == today),
            "last_count": count_data(count) if count else None,
        })
    return result


def count_data(count) -> dict:
    return {
        "id": str(count.pk), "counted_on": count.counted_on.isoformat(), "created_at": count.created_at.isoformat(),
        "book_balance": str(count.book_balance), "counted_quantity": str(count.counted_quantity),
        "difference": str(count.difference), "discrepancy_note": count.discrepancy_note,
        "counted_by": count.created_by.username, "witness": count.witness.username,
    }
