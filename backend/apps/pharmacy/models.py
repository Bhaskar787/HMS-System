"""Pharmacy and narcotics records.

Two kinds of table:
- Records of what happened (dispense, return, override, register, count): append-only,
  in Python and by a database trigger (migration 0002).
- Facility-entered facts (allergies, safety rules): never edited, only retired with a
  reason, so past decisions can always be explained. None are shipped with the system.
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel, Facility, Tenant
from apps.core.tenant_context import TenantScopedManagerMixin
from apps.stores.models import InventoryItem, StockBatch, StockLedger, Store, TenantOwnedMixin


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("Pharmacy records are append-only.")

    def delete(self):
        raise AppendOnlyError("Pharmacy records are append-only.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("Pharmacy records are append-only.")


class TenantAppendOnlyManager(TenantScopedManagerMixin, models.Manager.from_queryset(AppendOnlyQuerySet)):
    pass


class AppendOnlyRecord(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="+")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantAppendOnlyManager()
    unscoped = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Pharmacy records are append-only.")
        if self.tenant_id is None and self.facility_id:
            self.tenant_id = self.facility.tenant_id
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Pharmacy records are append-only.")


# ---------------------------------------------------------------- dispensing

class PrescriptionFulfilment(TenantOwnedMixin, AuditedModel):
    """Pharmacy's side of one e-prescription. Created when pharmacy first acts on it;
    its row is what concurrent dispensers wait for."""

    class Status(models.TextChoices):
        OPEN = "open", "Partly dispensed"
        COMPLETED = "completed", "Fully dispensed"
        CLOSED = "closed", "Closed without dispensing the rest"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    prescription = models.OneToOneField("emr.Prescription", on_delete=models.PROTECT, related_name="fulfilment")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    close_reason = models.CharField(max_length=250, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(Q(status="closed", closed_at__isnull=False) & ~Q(close_reason=""))
                | (~Q(status="closed") & Q(closed_at__isnull=True, close_reason="")),
                name="pharmacy_closed_has_reason",
            ),
        ]
        indexes = [models.Index(fields=["facility", "status"], name="pharmacy_fulfil_status_idx")]


class Dispense(AppendOnlyRecord):
    """One hand-over of medicines at one pharmacy store."""

    number = models.CharField(max_length=40)
    request_id = models.UUIDField(help_text="Made by the screen, so a repeated click dispenses once.")
    prescription = models.ForeignKey("emr.Prescription", on_delete=models.PROTECT, related_name="dispenses")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="dispenses")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="+")
    witness = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    safety_checks = models.JSONField(default=dict, help_text="Which checks ran, and which had no rules to run with.")

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="pharmacy_dispense_number_unique"),
            models.UniqueConstraint(fields=["facility", "request_id"], name="pharmacy_dispense_request_once"),
            models.CheckConstraint(
                condition=Q(witness__isnull=True) | ~Q(witness=F("created_by")), name="pharmacy_dispense_two_people"
            ),
        ]
        indexes = [models.Index(fields=["patient", "-created_at"], name="pharmacy_disp_patient_idx")]


class DispenseLine(AppendOnlyRecord):
    """One prescription line dispensed from one batch."""

    dispense = models.ForeignKey(Dispense, on_delete=models.PROTECT, related_name="lines")
    prescription_item = models.ForeignKey("emr.PrescriptionItem", on_delete=models.PROTECT, related_name="dispense_lines")
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=12, decimal_places=2, help_text="In the item's issue unit")
    prescribed_units_each = models.DecimalField(
        max_digits=10, decimal_places=2,
        help_text="How much of the prescribed quantity one issue unit covers: 1 for a tablet, 100 for a 100 ml bottle.",
    )
    pack_excess = models.DecimalField(
        max_digits=12, decimal_places=2, default=0,
        help_text="Prescribed units given beyond the prescription because the pack is sealed: 40 for a 100 ml bottle against 60 ml.",
    )
    unit_price = models.DecimalField(
        max_digits=14, decimal_places=2, null=True, blank=True, help_text="Batch MRP. Empty when the batch has none."
    )
    charge = models.ForeignKey("charges.PendingCharge", on_delete=models.PROTECT, related_name="+")
    is_substitution = models.BooleanField(default=False)
    substitution_reason = models.CharField(max_length=250, blank=True)
    batch_override_reason = models.CharField(max_length=250, blank=True)
    controlled_mismatch_reason = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gt=0, prescribed_units_each__gt=0), name="pharmacy_line_quantity_positive"
            ),
            models.CheckConstraint(condition=Q(pack_excess__gte=0), name="pharmacy_line_excess_not_negative"),
            models.CheckConstraint(
                condition=Q(is_substitution=False) | ~Q(substitution_reason=""), name="pharmacy_substitution_has_reason"
            ),
        ]


class SafetyOverride(AppendOnlyRecord):
    """A pharmacist's reason for dispensing despite an alert, with the alert as it read."""

    dispense = models.ForeignKey(Dispense, on_delete=models.PROTECT, related_name="overrides")
    prescription_item = models.ForeignKey("emr.PrescriptionItem", on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=16)
    alert_key = models.CharField(max_length=160)
    message = models.TextField()
    reason = models.CharField(max_length=250)

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [models.CheckConstraint(condition=~Q(reason=""), name="pharmacy_override_has_reason")]


class DispenseReturn(AppendOnlyRecord):
    number = models.CharField(max_length=40)
    request_id = models.UUIDField()
    dispense_line = models.ForeignKey(DispenseLine, on_delete=models.PROTECT, related_name="returns")
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    is_resaleable = models.BooleanField(help_text="Sealed, stored properly and unexpired: goes back on the shelf.")
    dispense_again = models.BooleanField(
        default=False, help_text="Dispensing mistake: the returned quantity may be dispensed again."
    )
    reason = models.CharField(max_length=250)
    witness = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    replacement_charge = models.ForeignKey(
        "charges.PendingCharge", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Charge for what the patient kept. Empty when everything came back.",
    )
    credit_note = models.ForeignKey(
        "billing.CreditNote", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Linked billing credit note when returning an already-billed medicine.",
    )
    refund = models.ForeignKey(
        "billing.Refund", null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Linked cashier refund created when an overpaid invoice results from the return.",
    )

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="pharmacy_return_number_unique"),
            models.UniqueConstraint(fields=["facility", "request_id"], name="pharmacy_return_request_once"),
            models.CheckConstraint(condition=Q(quantity__gt=0) & ~Q(reason=""), name="pharmacy_return_valid"),
            models.CheckConstraint(
                condition=Q(witness__isnull=True) | ~Q(witness=F("created_by")), name="pharmacy_return_two_people"
            ),
        ]


# ---------------------------------------------------------------- controlled drugs

class ControlledDrugRegister(AppendOnlyRecord):
    """Every movement of a controlled drug, numbered, with the running balance of the item
    in that store. Written when the stock ledger row is saved, so the two cannot differ."""

    RETURN_DESTROY = "return_destroy"

    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="+")
    batch = models.ForeignKey(StockBatch, on_delete=models.PROTECT, related_name="+")
    sequence = models.PositiveIntegerField()
    entry_type = models.CharField(max_length=20, help_text="Stock movement type, or return_destroy")
    quantity = models.DecimalField(max_digits=14, decimal_places=2)
    qty_delta = models.DecimalField(max_digits=14, decimal_places=2)
    balance_before = models.DecimalField(max_digits=14, decimal_places=2)
    balance_after = models.DecimalField(max_digits=14, decimal_places=2)
    ledger_entry = models.OneToOneField(StockLedger, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    reference = models.CharField(max_length=64)
    reason = models.CharField(max_length=250, blank=True)
    patient = models.ForeignKey("patients.Patient", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    prescription = models.ForeignKey(
        "emr.Prescription", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    prescriber = models.CharField(max_length=250, blank=True, help_text="Name and council number when dispensed")
    witness = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-created_at", "-sequence"]
        constraints = [
            models.UniqueConstraint(fields=["store", "item", "sequence"], name="narcotics_register_sequence"),
            models.CheckConstraint(
                condition=Q(balance_after=F("balance_before") + F("qty_delta")), name="narcotics_register_adds_up"
            ),
            models.CheckConstraint(condition=Q(balance_after__gte=0), name="narcotics_balance_not_negative"),
            models.CheckConstraint(
                condition=Q(witness__isnull=True) | ~Q(witness=F("created_by")), name="narcotics_register_two_people"
            ),
            models.CheckConstraint(
                condition=~Q(entry_type__in=["dispense", "return_in", "return_destroy", "adjustment"])
                | Q(witness__isnull=False),
                name="narcotics_register_witnessed",
            ),
        ]


class ControlledDrugCount(AppendOnlyRecord):
    """A physical count against the register, by two people. A wrong count is counted again."""

    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="+")
    item = models.ForeignKey(InventoryItem, on_delete=models.PROTECT, related_name="+")
    counted_on = models.DateField()
    book_balance = models.DecimalField(max_digits=14, decimal_places=2)
    counted_quantity = models.DecimalField(max_digits=14, decimal_places=2)
    difference = models.DecimalField(max_digits=14, decimal_places=2)
    discrepancy_note = models.CharField(max_length=250, blank=True)
    witness = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(difference=F("counted_quantity") - F("book_balance"), counted_quantity__gte=0),
                name="narcotics_count_adds_up",
            ),
            models.CheckConstraint(
                condition=Q(difference=0) | ~Q(discrepancy_note=""), name="narcotics_discrepancy_has_note"
            ),
            models.CheckConstraint(condition=~Q(witness=F("created_by")), name="narcotics_count_two_people"),
        ]
        indexes = [models.Index(fields=["facility", "store", "item", "-created_at"], name="narcotics_count_latest_idx")]


# ---------------------------------------------------------------- facility-entered safety facts

class RetirableFact(TenantOwnedMixin, AuditedModel):
    """Entered by staff, never edited. A wrong one is retired with a reason and entered again."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    retired_at = models.DateTimeField(null=True, blank=True)
    retired_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    retire_reason = models.CharField(max_length=250, blank=True)

    class Meta:
        abstract = True


class PatientAllergy(RetirableFact):
    """A known allergy, or the statement that the patient was asked and has none.
    Neither one on file means nobody has asked, which is not the same as "none"."""

    class Severity(models.TextChoices):
        UNKNOWN = "unknown", "Not known"
        MILD = "mild", "Mild"
        MODERATE = "moderate", "Moderate"
        SEVERE = "severe", "Severe"

    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="allergies")
    none_known = models.BooleanField(default=False)
    substance = models.CharField(max_length=120, blank=True)
    reaction = models.CharField(max_length=250, blank=True)
    severity = models.CharField(max_length=10, choices=Severity.choices, default=Severity.UNKNOWN)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(none_known=True, substance="") | (Q(none_known=False) & ~Q(substance=""))),
                name="pharmacy_allergy_substance_or_none",
            ),
            models.UniqueConstraint(
                fields=["patient"], condition=Q(none_known=True, retired_at__isnull=True),
                name="pharmacy_allergy_one_none_known",
            ),
        ]


class SubstanceGroup(RetirableFact):
    """Puts a medicine into a named group, so that a rule or allergy on the group covers it."""

    group_name = models.CharField(max_length=120)
    substance = models.CharField(max_length=120)

    class Meta:
        ordering = ["group_name", "substance"]


class InteractionRule(RetirableFact):
    substance_a = models.CharField(max_length=120)
    substance_b = models.CharField(max_length=120)
    message = models.CharField(max_length=250, help_text="What the pharmacist should know or do")
    source = models.CharField(max_length=160, help_text="Where the facility took this from")

    class Meta:
        ordering = ["substance_a", "substance_b"]


class PaediatricDoseRule(RetirableFact):
    """Largest dose for patients under an age. Zero means: do not give."""

    substance = models.CharField(max_length=120)
    under_age_years = models.PositiveSmallIntegerField()
    unit = models.CharField(max_length=20, help_text="e.g. mg")
    per_kg = models.BooleanField(default=False)
    max_single_dose = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    max_daily_dose = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    source = models.CharField(max_length=160, help_text="Where the facility took this from")

    class Meta:
        ordering = ["substance", "under_age_years"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(max_single_dose__isnull=False) | Q(max_daily_dose__isnull=False)),
                name="pharmacy_dose_rule_has_limit",
            ),
            models.CheckConstraint(condition=Q(under_age_years__gt=0), name="pharmacy_dose_rule_age"),
        ]
