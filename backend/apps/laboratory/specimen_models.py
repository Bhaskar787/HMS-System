"""Immutable synthetic specimens, fulfilled requirement slots and collection history."""
from django.conf import settings
from django.db import models
from django.db.models import Q

from .models import CatalogueRecord

BARCODE_PATTERN = r"^[0-9A-F]{24}$"


class LabSpecimen(CatalogueRecord):
    class Status(models.TextChoices):
        COLLECTED = "collected", "Collected"
        RECEIVED = "received", "Received"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        INVALIDATED = "invalidated", "Invalidated"

    order = models.ForeignKey("laboratory.LabOrder", on_delete=models.PROTECT, related_name="specimens")
    collection_department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    collector = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    collected_at = models.DateTimeField(editable=False)
    specimen_type = models.CharField(max_length=32, editable=False)
    container_type = models.CharField(max_length=32, editable=False)
    barcode = models.CharField(max_length=24, editable=False)
    status = models.CharField(max_length=12, choices=Status, default=Status.COLLECTED, editable=False)
    revision = models.PositiveIntegerField(default=1, editable=False)
    ordered_tests = models.ManyToManyField("laboratory.LabOrderedTest", through="LabSpecimenAssignment",
                                          related_name="collected_specimens")

    class Meta:
        ordering = ["-collected_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["barcode"], name="lab_specimen_barcode_unique"),
            models.CheckConstraint(condition=Q(barcode__regex=BARCODE_PATTERN), name="lab_specimen_barcode_shape"),
            models.CheckConstraint(condition=Q(status__in=["collected", "received", "accepted", "rejected", "invalidated"],
                                               revision__gte=1), name="lab_specimen_status"),
        ]


class LabSpecimenAssignment(CatalogueRecord):
    specimen = models.ForeignKey(LabSpecimen, on_delete=models.PROTECT, related_name="assignments")
    ordered_test = models.ForeignKey("laboratory.LabOrderedTest", on_delete=models.PROTECT,
                                     related_name="specimen_assignments")
    requirement = models.ForeignKey("laboratory.LabSpecimenRequirement", on_delete=models.PROTECT,
                                    related_name="assignments")
    deactivated_by = models.ForeignKey("laboratory.LabSpecimenEvent", on_delete=models.PROTECT, null=True,
                                       related_name="deactivated_assignments")
    replaces = models.OneToOneField("self", on_delete=models.PROTECT, null=True, related_name="replacement")

    class Meta:
        ordering = ["ordered_test__position", "requirement__code"]
        constraints = [
            models.UniqueConstraint(fields=["ordered_test", "requirement"], condition=Q(deactivated_by__isnull=True),
                                    name="lab_specimen_active_slot"),
        ]


class LabSpecimenEvent(CatalogueRecord):
    class Kind(models.TextChoices):
        COLLECTED = "collected", "Collected"
        LABEL_ISSUED = "label_issued", "Label issued"
        LABEL_REPRINTED = "label_reprinted", "Label reprinted"
        RECEIVED = "received", "Received"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        INVALIDATED = "invalidated", "Invalidated"
        RECOLLECTION_REQUESTED = "recollection_requested", "Recollection requested"

    class ReprintReason(models.TextChoices):
        DAMAGED_LABEL = "damaged_label", "Damaged label"
        OUTPUT_FAILURE = "output_failure", "Output failure"
        REPLACEMENT_COPY = "replacement_copy", "Replacement copy"

    class RejectionReason(models.TextChoices):
        SYNTHETIC_REJECTION = "synthetic_rejection", "Synthetic rejection"
        SYNTHETIC_IDENTITY_HOLD = "synthetic_identity_hold", "Synthetic identity hold"

    class InvalidationReason(models.TextChoices):
        SYNTHETIC_INVALIDATION = "synthetic_invalidation", "Synthetic invalidation"
        SYNTHETIC_IDENTITY_HOLD = "synthetic_identity_hold", "Synthetic identity hold"

    specimen = models.ForeignKey(LabSpecimen, on_delete=models.PROTECT, related_name="events")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=24, choices=Kind)
    reason = models.CharField(max_length=32, blank=True)
    previous_status = models.CharField(max_length=12, choices=LabSpecimen.Status, blank=True)
    new_status = models.CharField(max_length=12, choices=LabSpecimen.Status, blank=True)
    location = models.ForeignKey("core.Department", on_delete=models.PROTECT, null=True, related_name="+")
    occurred_at = models.DateTimeField(editable=False)
    sequence = models.PositiveIntegerField(editable=False)

    class Meta:
        ordering = ["sequence"]
        constraints = [
            models.UniqueConstraint(fields=["specimen", "sequence"], name="lab_specimen_event_sequence"),
            models.UniqueConstraint(fields=["specimen", "kind"],
                                    condition=Q(kind__in=["collected", "label_issued", "received", "accepted",
                                                         "rejected", "invalidated", "recollection_requested"]),
                                    name="lab_specimen_event_one_initial"),
            models.CheckConstraint(condition=(
                Q(kind="collected", sequence=1, reason="")
                | Q(kind="label_issued", sequence=2, reason="")
                | Q(kind="label_reprinted", sequence__gte=3,
                    reason__in=["damaged_label", "output_failure", "replacement_copy"])
                | Q(kind__in=["received", "accepted", "recollection_requested"], sequence__gte=2, reason="")
                | Q(kind="rejected", sequence__gte=3, reason__in=["synthetic_rejection", "synthetic_identity_hold"])
                | Q(kind="invalidated", sequence__gte=4, reason__in=["synthetic_invalidation", "synthetic_identity_hold"])
            ), name="lab_specimen_event_kind_reason"),
        ]
