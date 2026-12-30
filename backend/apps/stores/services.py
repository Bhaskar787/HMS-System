from datetime import date
from decimal import Decimal

import nepali_datetime
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.core.audit import record_security_event
from apps.core.services import next_number

from .models import (
    GoodsReceiptLine,
    GoodsReceiptNote,
    InventoryItem,
    PurchaseOrder,
    PurchaseOrderLine,
    StockBatch,
    StockLedger,
    Store,
    StoreIndent,
    StoreIndentLine,
    Vendor,
)


def current_bs_fiscal_year(when: date | None = None) -> str:
    """Compute Nepal fiscal year string (resets 1 Shrawan), e.g. '2083-84'."""
    target = when or timezone.localdate()
    bs = nepali_datetime.date.from_datetime_date(target)
    start_year = bs.year if bs.month >= 4 else bs.year - 1
    end_two = (start_year + 1) % 100
    return f"{start_year:04d}-{end_two:02d}"


def _next_doc_number(facility, doc_type: str) -> str:
    fy = current_bs_fiscal_year()
    seq = next_number(facility.code, doc_type, fy)
    return f"{doc_type}/{fy}/{seq:05d}"


@transaction.atomic
def create_purchase_order(*, facility, store: Store, vendor: Vendor, lines: list[dict], actor, notes: str = "") -> PurchaseOrder:
    if not lines:
        raise ValidationError("At least one item line is required on a purchase order.")
    if store.facility_id != facility.id or vendor.facility_id != facility.id:
        raise ValidationError("Store and vendor must belong to the active facility.")
    po_number = _next_doc_number(facility, "PO")
    po = PurchaseOrder.objects.create(
        tenant=facility.tenant,
        facility=facility,
        po_number=po_number,
        store=store,
        vendor=vendor,
        status=PurchaseOrder.Status.DRAFT,
        notes=notes.strip(),
    )
    total = Decimal("0.00")
    for line in lines:
        item = InventoryItem.objects.get(pk=line["item_id"], facility=facility, is_active=True)
        qty = Decimal(str(line["qty_ordered"]))
        cost = Decimal(str(line["unit_cost"]))
        if qty <= 0 or cost < 0:
            raise ValidationError("Line quantities must be positive and unit cost non-negative.")
        PurchaseOrderLine.objects.create(
            purchase_order=po,
            item=item,
            qty_ordered=qty,
            unit_cost=cost,
        )
        total += qty * cost
    po.total_amount = total
    po.save(update_fields=["total_amount", "updated_at"])
    return po


@transaction.atomic
def approve_purchase_order(*, facility, po_id, actor, request=None) -> PurchaseOrder:
    po = PurchaseOrder.objects.select_for_update().get(pk=po_id, facility=facility)
    if po.status != PurchaseOrder.Status.DRAFT:
        raise ValidationError("Only draft purchase orders can be approved.")
    # Segregation of duties (report 7.2): creator cannot approve their own PO.
    if po.created_by_id is not None and actor is not None and po.created_by_id == actor.pk:
        raise ValidationError("Segregation of duties: the purchase order creator cannot approve it.")
    po.status = PurchaseOrder.Status.APPROVED
    po.approved_by = actor
    po.approved_at = timezone.now()
    po.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="stores.po.approved",
        result="success",
        resource_type="purchase_order",
        resource_id=po.po_number,
        metadata={"total_amount": str(po.total_amount)},
    )
    return po


@transaction.atomic
def receive_grn(*, facility, store: Store, vendor: Vendor, lines: list[dict], actor, purchase_order_id=None, invoice_no: str = "", qc_passed: bool = True, request=None) -> GoodsReceiptNote:
    if not lines:
        raise ValidationError("At least one received line is required on a GRN.")
    if store.facility_id != facility.id or vendor.facility_id != facility.id:
        raise ValidationError("Store and vendor must belong to the active facility.")
    po = None
    if purchase_order_id:
        po = PurchaseOrder.objects.select_for_update().get(pk=purchase_order_id, facility=facility)
        if po.status != PurchaseOrder.Status.APPROVED:
            raise ValidationError("GRN against a purchase order requires the PO to be approved first.")
        if po.vendor_id != vendor.id or po.store_id != store.id:
            raise ValidationError("GRN store and vendor must match the approved purchase order.")

    grn_number = _next_doc_number(facility, "GRN")
    grn = GoodsReceiptNote.objects.create(
        tenant=facility.tenant,
        facility=facility,
        grn_number=grn_number,
        store=store,
        vendor=vendor,
        purchase_order=po,
        invoice_no=invoice_no.strip(),
        qc_passed=qc_passed,
        received_at=timezone.now(),
    )
    for line in lines:
        item = InventoryItem.objects.get(pk=line["item_id"], facility=facility, is_active=True)
        qty_received = Decimal(str(line["qty_received"]))
        free_qty = Decimal(str(line.get("free_qty", "0.00")))
        unit_cost = Decimal(str(line["unit_cost"]))
        mrp = Decimal(str(line["mrp"]))
        expiry_date = line.get("expiry_date") or None
        batch_no = str(line["batch_no"]).strip()
        if not batch_no or qty_received <= 0 or free_qty < 0 or unit_cost < 0 or mrp < 0:
            raise ValidationError("Invalid batch, quantity, or pricing on GRN line.")
        batch, _ = StockBatch.objects.update_or_create(
            facility=facility,
            item=item,
            batch_no=batch_no,
            defaults={
                "tenant": facility.tenant,
                "vendor": vendor,
                "serial_no": str(line.get("serial_no", "")).strip(),
                "expiry_date": expiry_date,
                "unit_cost": unit_cost,
                "mrp": mrp,
            },
        )
        GoodsReceiptLine.objects.create(
            grn=grn,
            item=item,
            batch=batch,
            qty_received=qty_received,
            free_qty=free_qty,
            unit_cost=unit_cost,
            mrp=mrp,
        )
        if qc_passed:
            total_units = (qty_received + free_qty) * item.conversion_factor
            StockLedger.objects.create(
                tenant=facility.tenant,
                facility=facility,
                store=store,
                item=item,
                batch=batch,
                movement_type=StockLedger.MovementType.GRN,
                qty_delta=total_units,
                unit_cost=unit_cost,
                reference_type="grn",
                reference_id=grn.grn_number,
                reason=f"Goods received ({vendor.code})",
                created_by=actor,
            )
        if po is not None:
            po_line = PurchaseOrderLine.objects.filter(purchase_order=po, item=item).first()
            if po_line is not None:
                po_line.qty_received += qty_received
                po_line.save(update_fields=["qty_received", "updated_at"])
    if po is not None:
        po.status = PurchaseOrder.Status.RECEIVED
        po.save(update_fields=["status", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="stores.grn.received",
        result="success",
        resource_type="grn",
        resource_id=grn.grn_number,
        metadata={"qc_passed": qc_passed, "lines": len(lines)},
    )
    return grn


@transaction.atomic
def create_indent(*, facility, from_store: Store, to_store: Store, lines: list[dict]) -> StoreIndent:
    if not lines:
        raise ValidationError("At least one item line is required on a store indent.")
    if from_store.facility_id != facility.id or to_store.facility_id != facility.id:
        raise ValidationError("Both stores must belong to the active facility.")
    if from_store.id == to_store.id:
        raise ValidationError("Source and destination stores must differ.")
    indent_number = _next_doc_number(facility, "IND")
    indent = StoreIndent.objects.create(
        tenant=facility.tenant,
        facility=facility,
        indent_number=indent_number,
        from_store=from_store,
        to_store=to_store,
        status=StoreIndent.Status.REQUESTED,
    )
    for line in lines:
        item = InventoryItem.objects.get(pk=line["item_id"], facility=facility, is_active=True)
        qty = Decimal(str(line["qty_requested"]))
        if qty <= 0:
            raise ValidationError("Requested quantity must be positive.")
        StoreIndentLine.objects.create(indent=indent, item=item, qty_requested=qty)
    return indent


def _fefo_deduct_from_store(*, facility, store: Store, item: InventoryItem, qty_needed: Decimal, movement_type: str, reference_type: str, reference_id: str, reason: str, actor):
    """Lock source store batches in FEFO order and deduct without ever going negative."""
    today = timezone.localdate()
    batches = list(
        StockBatch.objects.select_for_update()
        .filter(facility=facility, item=item)
        .order_by("expiry_date", "batch_no")
    )
    remaining = qty_needed
    transfers = []
    for batch in batches:
        if remaining <= 0:
            break
        if batch.expiry_date is not None and batch.expiry_date < today:
            continue
        bal = (
            StockLedger.objects.filter(facility=facility, store=store, item=item, batch=batch)
            .aggregate(total=Sum("qty_delta"))["total"]
            or Decimal("0")
        )
        if bal <= 0:
            continue
        take = min(remaining, bal)
        StockLedger.objects.create(
            tenant=facility.tenant,
            facility=facility,
            store=store,
            item=item,
            batch=batch,
            movement_type=movement_type,
            qty_delta=-take,
            unit_cost=batch.unit_cost,
            reference_type=reference_type,
            reference_id=reference_id,
            reason=reason,
            created_by=actor,
        )
        transfers.append((batch, take, batch.unit_cost))
        remaining -= take
    if remaining > 0:
        raise ValidationError(f"Insufficient non-expired stock in {store.code} for {item.sku}.")
    return transfers


@transaction.atomic
def issue_indent(*, facility, indent_id, actor, request=None) -> StoreIndent:
    indent = StoreIndent.objects.select_for_update().select_related("from_store", "to_store").get(
        pk=indent_id, facility=facility
    )
    if indent.status != StoreIndent.Status.REQUESTED:
        raise ValidationError("Only requested indents can be issued.")
    for line in indent.lines.select_related("item"):
        transfers = _fefo_deduct_from_store(
                facility=facility,
                store=indent.from_store,
                item=line.item,
                qty_needed=line.qty_requested,
                movement_type=StockLedger.MovementType.TRANSFER_OUT,
                reference_type="indent",
                reference_id=indent.indent_number,
                reason=f"Transfer to {indent.to_store.code}",
                actor=actor,
        )
        for batch, qty_moved, unit_cost in transfers:
            StockLedger.objects.create(
                tenant=facility.tenant,
                facility=facility,
                store=indent.to_store,
                item=line.item,
                batch=batch,
                movement_type=StockLedger.MovementType.TRANSFER_IN,
                qty_delta=qty_moved,
                unit_cost=unit_cost,
                reference_type="indent",
                reference_id=indent.indent_number,
                reason=f"Received from {indent.from_store.code}",
                created_by=actor,
            )
        line.qty_issued = line.qty_requested
        line.save(update_fields=["qty_issued", "updated_at"])
    indent.status = StoreIndent.Status.ISSUED
    indent.issued_by = actor
    indent.issued_at = timezone.now()
    indent.save(update_fields=["status", "issued_by", "issued_at", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="stores.indent.issued",
        result="success",
        resource_type="indent",
        resource_id=indent.indent_number,
        metadata={"from_store": indent.from_store.code, "to_store": indent.to_store.code},
    )
    return indent


@transaction.atomic
def adjust_stock(*, facility, store: Store, item: InventoryItem, batch: StockBatch, qty_delta: Decimal, reason: str, actor, request=None) -> StockLedger:
    if not reason.strip():
        raise ValidationError("A stock adjustment requires an explicit reason.")
    if qty_delta == 0:
        raise ValidationError("Adjustment quantity cannot be zero.")
    locked_batch = StockBatch.objects.select_for_update().get(pk=batch.pk, facility=facility)
    current = (
        StockLedger.objects.filter(facility=facility, store=store, item=item, batch=locked_batch)
        .aggregate(total=Sum("qty_delta"))["total"]
        or Decimal("0")
    )
    if current + qty_delta < 0:
        raise ValidationError("Stock adjustment cannot make batch balance negative.")
    entry = StockLedger.objects.create(
        tenant=facility.tenant,
        facility=facility,
        store=store,
        item=item,
        batch=batch,
        movement_type=StockLedger.MovementType.ADJUSTMENT,
        qty_delta=qty_delta,
        unit_cost=batch.unit_cost,
        reference_type="adjustment",
        reference_id=str(batch.batch_no),
        reason=reason.strip(),
        created_by=actor,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="stores.stock.adjusted",
        result="success",
        resource_type="store",
        resource_id=store.code,
        metadata={"sku": item.sku, "qty_delta": str(qty_delta)},
    )
    return entry
