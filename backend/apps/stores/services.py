from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation

import nepali_datetime
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Sum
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
    StockBatchCorrection,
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


def next_doc_number(facility, doc_type: str) -> str:
    fy = current_bs_fiscal_year()
    seq = next_number(facility.code, doc_type, fy)
    return f"{doc_type}/{fy}/{seq:05d}"


CENT = Decimal("0.01")


def _decimal(value, label: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        number = None
    if number is None or not number.is_finite():
        raise ValidationError(f"Enter a valid number for {label}.")
    return number


def per_issue_unit(pack_amount: Decimal, item: InventoryItem, *, rounding) -> Decimal:
    """Price of one issue unit (tablet) from the price of one purchase unit (box)."""
    return (pack_amount / item.conversion_factor).quantize(CENT, rounding=rounding)


@transaction.atomic  # a stock row and its register entry are saved together or not at all
def post_movement(*, facility, store, item, batch, movement_type, qty_delta, unit_cost, reference_type, reference_id,
                  reason, actor, controlled=None) -> StockLedger:
    """The one way to write stock. For controlled drugs the narcotics register listens to
    this row being saved; `controlled` carries the witness and patient it must record."""
    entry = StockLedger(
        tenant=facility.tenant, facility=facility, store=store, item=item, batch=batch, movement_type=movement_type,
        qty_delta=qty_delta, unit_cost=unit_cost, reference_type=reference_type, reference_id=reference_id,
        reason=reason, created_by=actor,
    )
    entry.controlled_context = controlled or {}
    entry.save()
    return entry


@transaction.atomic
def create_purchase_order(*, facility, store: Store, vendor: Vendor, lines: list[dict], actor, notes: str = "") -> PurchaseOrder:
    if not lines:
        raise ValidationError("At least one item line is required on a purchase order.")
    if store.facility_id != facility.id or vendor.facility_id != facility.id:
        raise ValidationError("Store and vendor must belong to the active facility.")
    po_number = next_doc_number(facility, "PO")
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
        qty = _decimal(line["qty_ordered"], "the ordered quantity")
        cost = _decimal(line["unit_cost"], "the unit cost")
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
    """Receive goods. Quantity, cost and MRP are entered per purchase unit (as on the
    invoice and the pack) and kept that way on the GRN line. Stock, batch and ledger
    use the issue unit, so a box MRP becomes a tablet MRP, rounded down so that the
    tablets of a box never cost more than the box."""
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

    grn_number = next_doc_number(facility, "GRN")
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
    # One item order for every stock writer, so that two of them cannot deadlock.
    for line in sorted(lines, key=lambda row: str(row["item_id"])):
        item = InventoryItem.objects.get(pk=line["item_id"], facility=facility, is_active=True)
        qty_received = _decimal(line["qty_received"], "the received quantity")
        free_qty = _decimal(line.get("free_qty") or "0.00", "the free quantity")
        unit_cost = _decimal(line["unit_cost"], "the unit cost")
        mrp = _decimal(line["mrp"], "the MRP")
        expiry_date = line.get("expiry_date") or None
        if isinstance(expiry_date, str):
            try:
                expiry_date = date.fromisoformat(expiry_date)
            except ValueError:
                raise ValidationError("Enter the expiry date as YYYY-MM-DD.") from None
        batch_no = str(line["batch_no"]).strip()
        if not batch_no or qty_received <= 0 or free_qty < 0 or unit_cost < 0 or mrp < 0:
            raise ValidationError("Invalid batch, quantity, or pricing on GRN line.")
        issue_cost = per_issue_unit(unit_cost, item, rounding=ROUND_HALF_UP)
        issue_mrp = per_issue_unit(mrp, item, rounding=ROUND_DOWN)
        batch, created = StockBatch.objects.get_or_create(
            facility=facility,
            item=item,
            batch_no=batch_no,
            defaults={
                "tenant": facility.tenant,
                "vendor": vendor,
                "serial_no": str(line.get("serial_no", "")).strip(),
                "expiry_date": expiry_date,
                "unit_cost": issue_cost,
                "mrp": issue_mrp,
            },
        )
        # Stock of this batch may already be on the shelf or sold at its printed price and expiry.
        if not created and (batch.expiry_date, batch.mrp) != (expiry_date, issue_mrp):
            raise ValidationError(
                f"Batch {batch_no} of {item.sku} is already recorded with expiry {batch.expiry_date or 'not set'} and "
                f"MRP {batch.mrp} per {item.issue_unit}. Check the pack: a different expiry or MRP needs its own batch number."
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
            post_movement(
                facility=facility, store=store, item=item, batch=batch,
                movement_type=StockLedger.MovementType.GRN, qty_delta=total_units, unit_cost=issue_cost,
                reference_type="grn", reference_id=grn.grn_number, reason=f"Goods received ({vendor.code})", actor=actor,
            )
        if po is not None and qc_passed:
            po_line = PurchaseOrderLine.objects.filter(purchase_order=po, item=item).first()
            if po_line is not None:
                po_line.qty_received += qty_received
                po_line.save(update_fields=["qty_received", "updated_at"])
    # A part delivery leaves the order approved, so the rest can still be received.
    if po is not None and not po.lines.filter(qty_received__lt=F("qty_ordered")).exists():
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
    indent_number = next_doc_number(facility, "IND")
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
        qty = _decimal(line["qty_requested"], "the requested quantity")
        if qty <= 0:
            raise ValidationError("Requested quantity must be positive.")
        StoreIndentLine.objects.create(indent=indent, item=item, qty_requested=qty)
    return indent


def available_batches(*, facility, store: Store, item: InventoryItem, lock: bool = False) -> list[tuple[StockBatch, Decimal]]:
    """Batches of the item with unexpired stock in this store, first to expire first."""
    batches = StockBatch.objects.filter(facility=facility, item=item).order_by(F("expiry_date").asc(nulls_last=True), "batch_no")
    if lock:
        # NO KEY: a delivery or register entry that only refers to the batch does not wait, so it cannot deadlock.
        batches = batches.select_for_update(no_key=True)
    batches = list(batches)  # lock first, then read balances
    balances = dict(
        StockLedger.objects.filter(facility=facility, store=store, item=item)
        .order_by().values("batch_id").annotate(total=Sum("qty_delta")).values_list("batch_id", "total")
    )
    today = timezone.localdate()
    return [
        (batch, balances[batch.pk]) for batch in batches
        if balances.get(batch.pk, 0) > 0 and (batch.expiry_date is None or batch.expiry_date >= today)
    ]


@transaction.atomic
def fefo_deduct(*, facility, store: Store, item: InventoryItem, qty_needed: Decimal, movement_type: str, reference_type: str,
                reference_id: str, reason: str, actor, batch: StockBatch | None = None, controlled=None):
    """Lock the item's batches and take stock first-expired-first-out, never below zero and
    never from an expired batch. `batch` limits it to one chosen batch."""
    if qty_needed <= 0:
        raise ValidationError("Quantity must be positive.")
    available = available_batches(facility=facility, store=store, item=item, lock=True)
    if batch is not None:
        if batch.expiry_date is not None and batch.expiry_date < timezone.localdate():
            raise ValidationError(f"Batch {batch.batch_no} of {item.sku} expired on {batch.expiry_date} and cannot be used.")
        available = [row for row in available if row[0].pk == batch.pk]
    if sum((balance for _, balance in available), Decimal("0")) < qty_needed:
        where = f"batch {batch.batch_no} in {store.code}" if batch is not None else store.code
        raise ValidationError(f"Insufficient non-expired stock in {where} for {item.sku}.")
    remaining = qty_needed
    taken = []
    for row, balance in available:
        if remaining <= 0:
            break
        take = min(remaining, balance)
        post_movement(
            facility=facility, store=store, item=item, batch=row, movement_type=movement_type, qty_delta=-take,
            unit_cost=row.unit_cost, reference_type=reference_type, reference_id=reference_id, reason=reason,
            actor=actor, controlled=controlled,
        )
        taken.append((row, take, row.unit_cost))
        remaining -= take
    return taken


@transaction.atomic
def issue_indent(*, facility, indent_id, actor, request=None) -> StoreIndent:
    indent = StoreIndent.objects.select_for_update().select_related("from_store", "to_store").get(
        pk=indent_id, facility=facility
    )
    if indent.status != StoreIndent.Status.REQUESTED:
        raise ValidationError("Only requested indents can be issued.")
    lines = list(indent.lines.select_related("item").order_by("item_id"))
    if (actor is None or indent.created_by_id in (None, actor.pk)) and any(line.item.is_narcotic for line in lines):
        raise ValidationError("Controlled drugs need two people: someone other than the requester must issue this indent.")
    for line in lines:
        transfers = fefo_deduct(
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
            post_movement(
                facility=facility, store=indent.to_store, item=line.item, batch=batch,
                movement_type=StockLedger.MovementType.TRANSFER_IN, qty_delta=qty_moved, unit_cost=unit_cost,
                reference_type="indent", reference_id=indent.indent_number,
                reason=f"Received from {indent.from_store.code}", actor=actor,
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
def adjust_stock(*, facility, store: Store, item: InventoryItem, batch: StockBatch, qty_delta: Decimal, reason: str, actor, request=None, controlled=None) -> StockLedger:
    if item.is_narcotic and not (controlled or {}).get("witness"):
        raise ValidationError("Controlled drug stock is adjusted in the narcotics register, with a witness.")
    if not reason.strip():
        raise ValidationError("A stock adjustment requires an explicit reason.")
    if qty_delta == 0:
        raise ValidationError("Adjustment quantity cannot be zero.")
    locked_batch = StockBatch.objects.select_for_update(no_key=True).get(pk=batch.pk, facility=facility)
    current = (
        StockLedger.objects.filter(facility=facility, store=store, item=item, batch=locked_batch)
        .aggregate(total=Sum("qty_delta"))["total"]
        or Decimal("0")
    )
    if current + qty_delta < 0:
        raise ValidationError("Stock adjustment cannot make batch balance negative.")
    entry = post_movement(
        facility=facility, store=store, item=item, batch=batch, movement_type=StockLedger.MovementType.ADJUSTMENT,
        qty_delta=qty_delta, unit_cost=batch.unit_cost, reference_type="adjustment", reference_id=str(batch.batch_no),
        reason=reason.strip(), actor=actor, controlled=controlled,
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


_UNSET = object()


@transaction.atomic
def request_batch_correction(
    *,
    facility,
    batch_id,
    expiry_date=_UNSET,
    unit_cost=None,
    mrp=None,
    reason: str,
    actor,
    request=None,
) -> StockBatchCorrection:
    """Queue a batch expiry/price correction for a second supervisor to approve."""
    clean_reason = (reason or "").strip()
    if not clean_reason:
        raise ValidationError("Give a reason for correcting this batch.")
    batch = StockBatch.objects.select_for_update().select_related("item").get(pk=batch_id, facility=facility)
    if StockBatchCorrection.objects.filter(
        facility=facility, batch=batch, status=StockBatchCorrection.Status.PENDING
    ).exists():
        raise ValidationError("A correction request for this batch is already waiting for approval.")

    next_expiry = batch.expiry_date if expiry_date is _UNSET else expiry_date
    next_cost = batch.unit_cost if unit_cost is None else _decimal(unit_cost, "the unit cost")
    next_mrp = batch.mrp if mrp is None else _decimal(mrp, "the MRP")
    if next_cost < 0 or next_mrp < 0:
        raise ValidationError("Batch prices cannot be negative.")
    if next_expiry == batch.expiry_date and next_cost == batch.unit_cost and next_mrp == batch.mrp:
        raise ValidationError("Change at least one field (expiry date, unit cost, or MRP).")

    row = StockBatchCorrection.objects.create(
        tenant=facility.tenant,
        facility=facility,
        batch=batch,
        old_expiry_date=batch.expiry_date,
        old_unit_cost=batch.unit_cost,
        old_mrp=batch.mrp,
        new_expiry_date=next_expiry,
        new_unit_cost=next_cost,
        new_mrp=next_mrp,
        reason=clean_reason,
        created_by=actor,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="stores.batch.correction_requested",
        result="success",
        resource_type="stock_batch",
        resource_id=batch.pk,
        metadata={"sku": batch.item.sku, "batch_no": batch.batch_no},
    )
    return row


@transaction.atomic
def decide_batch_correction(
    *,
    facility,
    correction_id,
    approve: bool,
    decision_note: str = "",
    actor,
    request=None,
) -> StockBatchCorrection:
    """Approve or reject a batch correction. A different supervisor must decide."""
    row = (
        StockBatchCorrection.objects.select_for_update()
        .select_related("batch__item")
        .get(pk=correction_id, facility=facility)
    )
    if row.status != StockBatchCorrection.Status.PENDING:
        raise ValidationError("Only pending batch corrections can be decided.")
    if row.created_by_id is None or actor is None or row.created_by_id == actor.pk:
        raise ValidationError("Segregation of duties: another supervisor must decide this batch correction.")
    note = (decision_note or "").strip()
    if not approve and not note:
        raise ValidationError("Give a reason when rejecting a batch correction.")

    if approve:
        batch = StockBatch.objects.select_for_update().get(pk=row.batch_id, facility=facility)
        batch.expiry_date = row.new_expiry_date
        batch.unit_cost = row.new_unit_cost
        batch.mrp = row.new_mrp
        batch.updated_by = actor
        batch.save(update_fields=["expiry_date", "unit_cost", "mrp", "updated_by", "updated_at"])
        try:
            from apps.platform_ops.outbox import emit_event
            emit_event(
                facility=facility,
                event_type="stores.batch_corrected",
                aggregate_type="stock_batch",
                aggregate_id=batch.pk,
                payload={
                    "batch_no": batch.batch_no,
                    "sku": batch.item.sku,
                    "expiry_date": batch.expiry_date.isoformat() if batch.expiry_date else None,
                    "unit_cost": str(batch.unit_cost),
                    "mrp": str(batch.mrp),
                },
            )
        except Exception:
            pass

    row.status = StockBatchCorrection.Status.APPROVED if approve else StockBatchCorrection.Status.REJECTED
    row.decided_by = actor
    row.decided_at = timezone.now()
    row.decision_note = note
    row.save(update_fields=["status", "decided_by", "decided_at", "decision_note", "updated_at"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="stores.batch.correction_approved" if approve else "stores.batch.correction_rejected",
        result="success",
        resource_type="stock_batch",
        resource_id=row.batch_id,
        metadata={"correction_id": str(row.pk), "batch_no": row.batch.batch_no},
    )
    return row
