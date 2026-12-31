import uuid

from django.db import models
from django.db.models import Q

from apps.core.models import AuditedModel, Facility, Tenant
from apps.core.tenant_context import TenantScopedManager


class PendingCharge(AuditedModel):
    """One billable event, recorded by the module where the work happened.

    Clinical and pharmacy modules never touch invoices: they call
    services.capture_charge(). Billing prices the row and marks it billed.
    """

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting to be billed"
        BILLED = "billed", "Billed"
        CANCELLED = "cancelled", "Cancelled before billing"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="+")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="pending_charges")

    # The event that caused the charge. Unique, so a retry never charges twice.
    source_module = models.CharField(max_length=32, help_text="Module catalog code, e.g. pharmacy")
    source_type = models.CharField(max_length=40, help_text="e.g. dispense_line, er_visit")
    source_id = models.CharField(max_length=64)
    charge_key = models.CharField(max_length=40, default="main", help_text="Separates several charges from one source")

    service_code = models.CharField(max_length=40)
    description = models.CharField(max_length=250)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    unit_price = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True,
        help_text="Set only when the source fixes the price (e.g. medicine MRP). Empty: billing prices it.",
    )
    occurred_at = models.DateTimeField()

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    billed_reference = models.CharField(max_length=64, blank=True)
    cancel_reason = models.CharField(max_length=250, blank=True)
    replaces = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="replaced_by",
        help_text="The billed charge this one bills again, after its invoice was cancelled by a credit note.")
    # The work was cancelled after it was billed: the bill stays, and needs a credit note.
    source_cancelled_at = models.DateTimeField(null=True, blank=True)
    source_cancel_reason = models.CharField(max_length=250, blank=True)

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        ordering = ["occurred_at", "created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "source_module", "source_type", "source_id", "charge_key"],
                name="charges_one_per_source_event",
            ),
            models.CheckConstraint(condition=Q(quantity__gt=0), name="charges_quantity_positive"),
            models.CheckConstraint(
                condition=Q(unit_price__isnull=True) | Q(unit_price__gte=0), name="charges_price_nonnegative"
            ),
            models.CheckConstraint(
                condition=(Q(status="billed") & ~Q(billed_reference="")) | (~Q(status="billed") & Q(billed_reference="")),
                name="charges_billed_has_reference",
            ),
            models.CheckConstraint(
                condition=~Q(status="cancelled") | ~Q(cancel_reason=""), name="charges_cancelled_has_reason"
            ),
        ]
        indexes = [models.Index(fields=["facility", "patient", "status"], name="charges_patient_status_idx")]

    def __str__(self):
        return f"{self.service_code} x {self.quantity} ({self.status})"
