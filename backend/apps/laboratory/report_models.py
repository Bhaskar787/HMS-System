"""Private report identities, sealed manifests, and generation attempts."""
from django.conf import settings
from django.db import models
from django.db.models import Q

from .models import CatalogueRecord


class LabReport(CatalogueRecord):
    order = models.OneToOneField("laboratory.LabOrder", on_delete=models.PROTECT, related_name="internal_report")
    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT, related_name="+")
    number = models.CharField(max_length=40, unique=True)
    sequence = models.PositiveBigIntegerField()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility", "sequence"], name="lab_report_facility_sequence"),
            models.CheckConstraint(condition=Q(sequence__gte=1), name="lab_report_positive_sequence"),
        ]


class LabReportVersion(CatalogueRecord):
    report = models.ForeignKey(LabReport, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    template = models.CharField(max_length=32)
    snapshot = models.JSONField()
    sealed_at = models.DateTimeField(null=True)
    invalidated_by = models.ForeignKey("laboratory.LabSpecimenEvent", on_delete=models.PROTECT, null=True, related_name="+")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    expected_order_revision = models.PositiveIntegerField()
    idempotency_key = models.CharField(max_length=128, editable=False)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["report", "number"], name="lab_report_version_number"),
            models.UniqueConstraint(fields=["requested_by", "idempotency_key"], name="lab_report_prepare_key"),
            models.CheckConstraint(condition=Q(number__gte=1, expected_order_revision__gte=1),
                                   name="lab_report_positive_version"),
        ]


class LabReportResult(CatalogueRecord):
    version = models.ForeignKey(LabReportVersion, on_delete=models.PROTECT, related_name="manifest")
    result_set = models.ForeignKey("laboratory.LabResultSet", on_delete=models.PROTECT, related_name="report_entries")
    ordered_test = models.ForeignKey("laboratory.LabOrderedTest", on_delete=models.PROTECT, related_name="+")
    verification = models.ForeignKey("laboratory.LabReviewDecision", on_delete=models.PROTECT, related_name="+")
    authorization = models.ForeignKey("laboratory.LabReviewDecision", on_delete=models.PROTECT, related_name="+")
    snapshot = models.JSONField()

    class Meta:
        ordering = ["ordered_test__position", "id"]
        constraints = [models.UniqueConstraint(fields=["version", "ordered_test"], name="lab_report_result_once")]


class LabReportArtifact(CatalogueRecord):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        READY = "ready", "Ready"
        FAILED = "failed", "Failed"

    version = models.ForeignKey(LabReportVersion, on_delete=models.PROTECT, related_name="artifacts")
    attempt = models.PositiveIntegerField()
    status = models.CharField(max_length=12, choices=Status, default=Status.PENDING)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    key = models.CharField(max_length=128, editable=False)
    lease_until = models.DateTimeField()
    finished_at = models.DateTimeField(null=True)
    content_hash = models.CharField(max_length=64, blank=True)
    size = models.PositiveIntegerField(null=True)
    failure_code = models.CharField(max_length=32, blank=True)

    class Meta:
        ordering = ["-attempt"]
        constraints = [
            models.UniqueConstraint(fields=["version", "attempt"], name="lab_report_artifact_attempt"),
            models.UniqueConstraint(fields=["requested_by", "key"], name="lab_report_generate_key"),
            models.UniqueConstraint(fields=["version"], condition=Q(status__in=["pending", "ready"]),
                                    name="lab_report_one_active_artifact"),
            models.CheckConstraint(condition=Q(attempt__gte=1), name="lab_report_positive_attempt"),
            models.CheckConstraint(condition=(
                Q(status="pending", finished_at__isnull=True, content_hash="", size__isnull=True, failure_code="")
                | Q(status="ready", finished_at__isnull=False, content_hash__regex=r"^[0-9a-f]{64}$", size__isnull=False, size__gt=0, failure_code="")
                | Q(status="failed", finished_at__isnull=False, content_hash="", size__isnull=True,
                    failure_code__in=["render_failed", "storage_failed", "version_ineligible", "lease_expired"])
            ), name="lab_report_artifact_outcome"),
        ]
