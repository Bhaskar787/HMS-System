import uuid
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import F, Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel, Facility, Tenant
from apps.core.tenant_context import TenantScopedManager, TenantScopedManagerMixin


class TenantOwnedMixin(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="+")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        abstract = True

    def _sync_tenant(self):
        if self.tenant_id is None and self.facility_id:
            self.tenant_id = self.facility.tenant_id

    def save(self, *args, **kwargs):
        self._sync_tenant()
        return super().save(*args, **kwargs)


class Store(TenantOwnedMixin, AuditedModel):
    """Hospital store hierarchy: central store, pharmacies, lab, OT, wards, sub-stores."""

    class Kind(models.TextChoices):
        CENTRAL = "central", "Central store"
        PHARMACY = "pharmacy", "Pharmacy outlet"
        LAB = "lab", "Laboratory sub-store"
        WARD = "ward", "Ward sub-store"
        OT = "ot", "Operation theatre store"
        SUB_STORE = "sub_store", "Other sub-store"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=24)
    name = models.CharField(max_length=160)
    kind = models.CharField(max_length=16, choices=Kind.choices, default=Kind.CENTRAL)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["facility__code", "code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="uniq_store_code_per_facility"),
        ]

    def __str__(self):
        return f"{self.facility.code}/{self.code} ({self.name})"


class Vendor(TenantOwnedMixin, AuditedModel):
    """Approved supplier with tax ID and rate-contract metadata."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=200)
    tax_number = models.CharField(max_length=40, blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)
    contact_email = models.EmailField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="uniq_vendor_code_per_facility"),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"


class InventoryItem(TenantOwnedMixin, AuditedModel):
    """Master catalog item across drugs, consumables, reagents, implants, and general stores."""

    class Category(models.TextChoices):
        DRUG = "drug", "Medicine / Drug"
        CONSUMABLE = "consumable", "Medical consumable"
        REAGENT = "reagent", "Lab reagent"
        IMPLANT = "implant", "Surgical implant"
        GENERAL = "general", "General store item"

    class ABC(models.TextChoices):
        A = "A", "Class A (high value)"
        B = "B", "Class B (medium value)"
        C = "C", "Class C (low value)"

    class VED(models.TextChoices):
        V = "V", "Vital"
        E = "E", "Essential"
        D = "D", "Desirable"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sku = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    generic_name = models.CharField(max_length=200, blank=True)
    category = models.CharField(max_length=16, choices=Category.choices, default=Category.CONSUMABLE)
    purchase_unit = models.CharField(max_length=30, default="Box")
    issue_unit = models.CharField(max_length=30, default="Unit")
    conversion_factor = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1.00"))
    min_level = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    max_level = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    reorder_level = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    abc_class = models.CharField(max_length=1, choices=ABC.choices, default=ABC.B)
    ved_class = models.CharField(max_length=1, choices=VED.choices, default=VED.E)
    is_narcotic = models.BooleanField(default=False)
    is_high_alert = models.BooleanField(default=False)
    is_lasa = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "sku"], name="uniq_inventory_sku_per_facility"),
            models.CheckConstraint(condition=Q(conversion_factor__gt=0), name="item_conversion_gt_zero"),
        ]

    def __str__(self):
        return f"{self.sku} - {self.name}"


class StockBatch(TenantOwnedMixin, AuditedModel):
    """Specific batch/lot of an item with expiry and optional implant serial.
    mrp and unit_cost are per issue unit (one tablet), not per box."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="batches")
    vendor = models.ForeignKey(Vendor, null=True, blank=True, on_delete=models.PROTECT, related_name="batches")
    batch_no = models.CharField(max_length=64)
    serial_no = models.CharField(max_length=80, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    mrp = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    unit_cost = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))

    class Meta:
        ordering = ["expiry_date", "batch_no"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "item", "batch_no"], name="uniq_batch_per_facility_item"),
            models.CheckConstraint(condition=Q(mrp__gte=0) & Q(unit_cost__gte=0), name="batch_prices_nonnegative"),
        ]

    def __str__(self):
        return f"{self.item.sku} [{self.batch_no}]"


class PurchaseOrder(TenantOwnedMixin, AuditedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    po_number = models.CharField(max_length=40)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="purchase_orders")
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="purchase_orders")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    total_amount = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    notes = models.TextField(blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["facility", "po_number"], name="uniq_po_number_per_facility")]


class PurchaseOrderLine(AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    purchase_order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="+")
    qty_ordered = models.DecimalField(max_digits=12, decimal_places=2)
    qty_received = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    unit_cost = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(qty_ordered__gt=0) & Q(qty_received__gte=0), name="po_line_qty_valid"),
        ]


class GoodsReceiptNote(TenantOwnedMixin, AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    grn_number = models.CharField(max_length=40)
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="grns")
    vendor = models.ForeignKey(Vendor, on_delete=models.PROTECT, related_name="grns")
    purchase_order = models.ForeignKey(
        PurchaseOrder, null=True, blank=True, on_delete=models.PROTECT, related_name="grns"
    )
    invoice_no = models.CharField(max_length=60, blank=True)
    qc_passed = models.BooleanField(default=True)
    received_at = models.DateTimeField()

    class Meta:
        ordering = ["-received_at"]
        constraints = [models.UniqueConstraint(fields=["facility", "grn_number"], name="uniq_grn_number_per_facility")]


class GoodsReceiptLine(AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    grn = models.ForeignKey(GoodsReceiptNote, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="grn_lines")
    qty_received = models.DecimalField(max_digits=12, decimal_places=2)
    free_qty = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))
    unit_cost = models.DecimalField(max_digits=14, decimal_places=2)
    mrp = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(qty_received__gt=0) & Q(free_qty__gte=0),
                name="grn_line_qty_valid",
            ),
        ]


class StoreIndent(TenantOwnedMixin, AuditedModel):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        ISSUED = "issued", "Issued"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    indent_number = models.CharField(max_length=40)
    from_store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="outgoing_indents")
    to_store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="incoming_indents")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.REQUESTED)
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    issued_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=~Q(from_store=F("to_store")), name="indent_distinct_stores"),
            models.UniqueConstraint(fields=["facility", "indent_number"], name="uniq_indent_number_per_facility"),
        ]


class StoreIndentLine(AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    indent = models.ForeignKey(StoreIndent, on_delete=models.CASCADE, related_name="lines")
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="+")
    qty_requested = models.DecimalField(max_digits=12, decimal_places=2)
    qty_issued = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal("0.00"))


class ImmutableStockLedgerQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("Stock ledger entries are immutable and cannot be modified.")

    def delete(self):
        raise AppendOnlyError("Stock ledger entries cannot be deleted.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("Stock ledger entries are immutable and cannot be modified.")


class TenantImmutableStockLedgerManager(
    TenantScopedManagerMixin, models.Manager.from_queryset(ImmutableStockLedgerQuerySet)
):
    pass


class StockLedger(models.Model):
    """Append-only stock movement ledger (architecture report 4.10 & 5.2).
    Stock on hand is always SUM(qty_delta) per (store, item, batch).
    """

    class MovementType(models.TextChoices):
        GRN = "grn", "Goods receipt (GRN)"
        TRANSFER_IN = "transfer_in", "Indent transfer in"
        TRANSFER_OUT = "transfer_out", "Indent transfer out"
        DISPENSE = "dispense", "Pharmacy dispense"
        RETURN_IN = "return_in", "Return to stock"
        ADJUSTMENT = "adjustment", "Approved stock adjustment"
        CONSUME = "consume", "Departmental consumption"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="+")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="ledger_entries")
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="ledger_entries")
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="ledger_entries")
    movement_type = models.CharField(max_length=20, choices=MovementType.choices)
    qty_delta = models.DecimalField(max_digits=14, decimal_places=2)
    unit_cost = models.DecimalField(max_digits=14, decimal_places=2, default=Decimal("0.00"))
    reference_type = models.CharField(max_length=40)
    reference_id = models.CharField(max_length=64)
    reason = models.CharField(max_length=250, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantImmutableStockLedgerManager()
    unscoped = ImmutableStockLedgerQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["facility", "store", "item"], name="stores_ledger_lookup_idx"),
            models.Index(fields=["batch", "-created_at"], name="stores_ledger_batch_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=~Q(qty_delta=0), name="stock_ledger_nonzero_delta"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Stock ledger rows are append-only.")
        if self.tenant_id is None and self.facility_id:
            self.tenant_id = self.facility.tenant_id
        if self.qty_delta == 0:
            raise ValidationError("Stock movement delta cannot be zero.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Stock ledger entries cannot be deleted.")


class StockBatchCorrection(TenantOwnedMixin, AuditedModel):
    """Two-person request/approval audit trail for correcting a batch's expiry date or prices."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="corrections")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    old_expiry_date = models.DateField(null=True, blank=True)
    old_unit_cost = models.DecimalField(max_digits=14, decimal_places=2)
    old_mrp = models.DecimalField(max_digits=14, decimal_places=2)
    new_expiry_date = models.DateField(null=True, blank=True)
    new_unit_cost = models.DecimalField(max_digits=14, decimal_places=2)
    new_mrp = models.DecimalField(max_digits=14, decimal_places=2)
    reason = models.CharField(max_length=250)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(new_unit_cost__gte=0) & Q(new_mrp__gte=0),
                name="batch_correction_prices_nonnegative",
            ),
            models.CheckConstraint(condition=~Q(reason=""), name="batch_correction_has_reason"),
            models.CheckConstraint(
                condition=Q(decided_by__isnull=True) | ~Q(decided_by=F("created_by")),
                name="batch_correction_two_people",
            ),
        ]
