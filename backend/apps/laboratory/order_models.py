"""Synthetic laboratory order records and immutable command receipts."""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from .models import CatalogueRecord, LabTestVersion


class LabOrder(CatalogueRecord):
    class Priority(models.TextChoices):
        ROUTINE = "routine", "Routine"
        URGENT = "urgent", "Urgent"

    class Status(models.TextChoices):
        SUBMITTED = "submitted", "Submitted"
        IN_PROGRESS = "in_progress", "In progress"
        CANCELLATION_REQUESTED = "cancellation_requested", "Cancellation requested"
        CANCELLED = "cancelled", "Cancelled"

    class Source(models.TextChoices):
        SYNTHETIC = "synthetic", "Synthetic standalone"

    class CancellationReason(models.TextChoices):
        NO_LONGER_NEEDED = "no_longer_needed", "No longer needed"
        ENTERED_IN_ERROR = "entered_in_error", "Entered in error"
        DUPLICATE_REQUEST = "duplicate_request", "Duplicate request"

    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="+")
    synthetic_provenance = models.ForeignKey("portal.SyntheticPortalProvenance", on_delete=models.PROTECT, related_name="+")
    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT, related_name="+")
    requesting_department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    performing_department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    ordering_practitioner = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    placed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    priority = models.CharField(max_length=8, choices=Priority, default=Priority.ROUTINE)
    clinical_context = models.CharField(max_length=280, blank=True)
    source = models.CharField(max_length=12, choices=Source, default=Source.SYNTHETIC, editable=False)
    source_request_id = models.UUIDField(default=uuid.uuid4, editable=False)
    encounter = models.ForeignKey("emr.Encounter", on_delete=models.PROTECT, null=True, blank=True, related_name="laboratory_orders")
    encounter_reference = models.CharField(max_length=120, blank=True, editable=False)
    emr_request_reference = models.CharField(max_length=120, blank=True, editable=False)
    accession = models.CharField(max_length=40, unique=True, editable=False)
    accession_sequence = models.PositiveBigIntegerField(editable=False)
    requested_at = models.DateTimeField(editable=False)
    status = models.CharField(max_length=24, choices=Status, default=Status.SUBMITTED)
    revision = models.PositiveIntegerField(default=1)
    cancellation_reason = models.CharField(max_length=24, choices=CancellationReason, blank=True)
    cancellation_requested_at = models.DateTimeField(null=True)
    cancellation_requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    cancelled_at = models.DateTimeField(null=True)
    cancelled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")

    class Meta:
        ordering = ["-requested_at", "-id"]
        indexes = [
            models.Index(fields=["facility", "performing_department", "status", "-requested_at"], name="lab_order_worklist"),
            models.Index(fields=["facility", "ordering_practitioner", "-requested_at"], name="lab_order_clinical"),
        ]
        constraints = [
            models.UniqueConstraint(fields=["facility", "accession_sequence"], name="lab_order_facility_sequence"),
            models.UniqueConstraint(fields=["facility", "source", "source_request_id"], name="lab_order_source_request"),
            models.CheckConstraint(condition=Q(accession_sequence__gte=1, revision__gte=1), name="lab_order_positive_identity"),
            models.CheckConstraint(condition=Q(source="synthetic", encounter_reference="", emr_request_reference=""),
                                   name="lab_order_synthetic_source"),
            models.CheckConstraint(condition=Q(priority__in=["routine", "urgent"]), name="lab_order_priority"),
            models.CheckConstraint(condition=(
                Q(status="submitted", revision=1, cancellation_reason="", cancellation_requested_at__isnull=True,
                  cancellation_requested_by__isnull=True, cancelled_at__isnull=True, cancelled_by__isnull=True)
                | Q(status="in_progress", revision__gte=2, cancellation_reason="", cancellation_requested_at__isnull=True,
                    cancellation_requested_by__isnull=True, cancelled_at__isnull=True, cancelled_by__isnull=True)
                | (Q(status="cancellation_requested", revision=2, cancellation_requested_at__isnull=False,
                     cancellation_requested_by__isnull=False, cancelled_at__isnull=True, cancelled_by__isnull=True)
                   & ~Q(cancellation_reason=""))
                | (Q(status="cancelled", revision=3, cancellation_requested_at__isnull=False,
                     cancellation_requested_by__isnull=False, cancelled_at__isnull=False, cancelled_by__isnull=False)
                   & ~Q(cancellation_reason=""))
            ), name="lab_order_cancellation_state"),
        ]


class LabOrderedTest(CatalogueRecord):
    class Kind(models.TextChoices):
        PANEL = "panel", "Panel group"
        TEST = "test", "Result-bearing test"

    order = models.ForeignKey(LabOrder, on_delete=models.PROTECT, related_name="items")
    test_version = models.ForeignKey(LabTestVersion, on_delete=models.PROTECT, related_name="+")
    parent = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="selected_members")
    panel_member = models.ForeignKey("laboratory.LabPanelMember", on_delete=models.PROTECT, null=True, related_name="+")
    kind = models.CharField(max_length=5, choices=Kind)
    position = models.PositiveIntegerField()
    assigned_to = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, null=True,
                                    related_name="laboratory_work")
    work_revision = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["order", "position"], name="lab_order_item_position"),
            models.UniqueConstraint(fields=["parent", "panel_member"], name="lab_order_selected_member"),
            models.CheckConstraint(condition=(
                Q(kind="panel", parent__isnull=True, panel_member__isnull=True)
                | Q(kind="test", parent__isnull=True, panel_member__isnull=True)
                | Q(kind="test", parent__isnull=False, panel_member__isnull=False)
            ), name="lab_order_item_kind_parent"),
            models.CheckConstraint(condition=~Q(parent=F("id")), name="lab_order_item_no_self"),
        ]


class LabCommandReceipt(CatalogueRecord):
    class Command(models.TextChoices):
        SUBMIT = "submit", "Submit"
        REQUEST_CANCELLATION = "request_cancellation", "Request cancellation"
        CANCEL = "cancel", "Cancel"
        COLLECT = "collect", "Collect"
        LABEL = "label", "Issue specimen label"
        REPRINT = "reprint", "Reprint specimen label"
        RECEIVE = "receive", "Receive specimen"
        ACCEPT = "accept", "Accept specimen"
        REJECT = "reject", "Reject specimen"
        INVALIDATE = "invalidate", "Invalidate specimen"
        RECOLLECT = "recollect", "Request specimen recollection"

    order = models.ForeignKey(LabOrder, on_delete=models.PROTECT, related_name="command_receipts")
    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    specimen_event = models.ForeignKey("laboratory.LabSpecimenEvent", on_delete=models.PROTECT, null=True,
                                      related_name="command_receipts")
    command = models.CharField(max_length=24, choices=Command)
    key = models.CharField(max_length=128)
    fingerprint = models.CharField(max_length=64)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility", "actor", "command", "key"], name="lab_command_idempotency"),
            models.CheckConstraint(condition=(
                Q(command__in=["submit", "request_cancellation", "cancel"], specimen_event__isnull=True)
                | Q(command__in=["collect", "label", "reprint", "receive", "accept", "reject", "invalidate", "recollect"],
                    specimen_event__isnull=False)
            ), name="lab_command_specimen_event"),
        ]
