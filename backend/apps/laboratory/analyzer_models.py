"""Synthetic analyzer transport records. No clinical result relationships."""
from django.conf import settings
from django.db import models
from django.db.models import F, Q

from .models import CatalogueRecord, FacilityCodeRecord


class LabInstrument(FacilityCodeRecord):
    class Status(models.TextChoices):
        DISABLED = "disabled", "Disabled"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    department = models.ForeignKey("core.Department", on_delete=models.PROTECT)
    name = models.CharField(max_length=120)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DISABLED)
    active_profile = models.ForeignKey("LabInstrumentProfile", null=True, on_delete=models.PROTECT, related_name="+")

    class Meta(FacilityCodeRecord.Meta):
        constraints = FacilityCodeRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(status__in=["disabled", "active", "suspended"]),
                                   name="lab_instrument_status"),
            models.CheckConstraint(condition=~Q(status="active") | Q(active_profile__isnull=False),
                                   name="lab_instrument_requires_profile"),
        ]


class LabInstrumentProfile(CatalogueRecord):
    instrument = models.ForeignKey(LabInstrument, on_delete=models.PROTECT, related_name="profiles")
    number = models.PositiveIntegerField()
    interface = models.CharField(max_length=24)
    message_version = models.PositiveSmallIntegerField()
    max_payload_bytes = models.PositiveIntegerField()
    contributors = models.JSONField(editable=False)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["instrument", "number"], name="lab_instrument_profile_number"),
            models.CheckConstraint(condition=Q(interface="synthetic_json", message_version=1,
                                               max_payload_bytes__gte=512, max_payload_bytes__lte=16384),
                                   name="lab_instrument_synthetic_profile"),
        ]


class LabInstrumentApproval(CatalogueRecord):
    profile = models.OneToOneField(LabInstrumentProfile, on_delete=models.PROTECT, related_name="approval")
    practitioner = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT)


class LabInstrumentCredential(CatalogueRecord):
    instrument = models.ForeignKey(LabInstrument, on_delete=models.PROTECT, related_name="credentials")
    secret_digest = models.CharField(max_length=64, editable=False)
    revoked_at = models.DateTimeField(null=True, editable=False)
    revoked_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["instrument"], condition=Q(revoked_at__isnull=True),
                                    name="lab_instrument_one_credential"),
            models.CheckConstraint(condition=Q(revoked_at__isnull=True, revoked_by__isnull=True)
                                   | Q(revoked_at__isnull=False, revoked_by__isnull=False),
                                   name="lab_instrument_revocation_pair"),
        ]


class LabAnalyzerMessage(CatalogueRecord):
    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        QUARANTINED = "quarantined", "Quarantined"

    instrument = models.ForeignKey(LabInstrument, on_delete=models.PROTECT)
    profile = models.ForeignKey(LabInstrumentProfile, on_delete=models.PROTECT)
    credential = models.ForeignKey(LabInstrumentCredential, on_delete=models.PROTECT)
    external_id = models.CharField(max_length=64, null=True)
    received_at = models.DateTimeField()
    content_hash = models.CharField(max_length=64)
    payload_size = models.PositiveIntegerField()
    encrypted_payload = models.TextField(editable=False)
    status = models.CharField(max_length=16, choices=Status.choices)
    reason = models.CharField(max_length=32, blank=True)
    conflicts_with = models.ForeignKey("self", null=True, on_delete=models.PROTECT, related_name="conflicts")

    class Meta:
        indexes = [models.Index(fields=["instrument", "status", "-received_at"], name="lab_analyzer_inbox_idx")]
        constraints = [
            models.UniqueConstraint(fields=["instrument", "external_id"],
                                    condition=Q(external_id__isnull=False, conflicts_with__isnull=True),
                                    name="lab_analyzer_external_id"),
            models.UniqueConstraint(fields=["instrument", "external_id", "content_hash"],
                                    condition=Q(external_id__isnull=False), name="lab_analyzer_replay_digest"),
            models.UniqueConstraint(fields=["instrument", "content_hash"],
                                    condition=Q(external_id__isnull=True), name="lab_analyzer_unidentified_digest"),
            models.CheckConstraint(condition=Q(payload_size__gte=1, payload_size__lte=16384),
                                   name="lab_analyzer_payload_bounds"),
            models.CheckConstraint(condition=Q(status="received", reason="", external_id__isnull=False,
                                               conflicts_with__isnull=True)
                                   | (Q(status="quarantined") & ~Q(reason="")),
                                   name="lab_analyzer_outcome"),
            models.CheckConstraint(condition=Q(conflicts_with__isnull=True)
                                   | (Q(reason="identifier_conflict", external_id__isnull=False)
                                      & ~Q(conflicts_with=F("id"))),
                                   name="lab_analyzer_conflict_shape"),
        ]


class LabAnalyzerIntakeEvent(CatalogueRecord):
    message = models.ForeignKey(LabAnalyzerMessage, on_delete=models.PROTECT, related_name="events")
    sequence = models.PositiveSmallIntegerField()
    kind = models.CharField(max_length=16)
    reason = models.CharField(max_length=32, blank=True)

    class Meta:
        ordering = ["sequence"]
        constraints = [
            models.UniqueConstraint(fields=["message", "sequence"], name="lab_analyzer_event_sequence"),
            models.CheckConstraint(condition=Q(sequence=1, kind="received", reason="")
                                   | Q(sequence=2, kind="validated", reason="")
                                   | (Q(sequence=2, kind="quarantined") & ~Q(reason="")),
                                   name="lab_analyzer_event_shape"),
        ]


class LabAnalyzerMapping(CatalogueRecord):
    """One exact wire code and unit pinned to a published parameter."""

    profile = models.ForeignKey(LabInstrumentProfile, on_delete=models.PROTECT, related_name="mappings")
    instrument_test_code = models.CharField(max_length=32)
    instrument_unit = models.CharField(max_length=24, blank=True)
    parameter = models.ForeignKey("LabParameter", on_delete=models.PROTECT)
    unit = models.ForeignKey("LabUnit", on_delete=models.PROTECT, null=True)

    class Meta:
        ordering = ["instrument_test_code"]
        constraints = [
            models.UniqueConstraint(fields=["profile", "instrument_test_code"], name="lab_analyzer_mapping_code"),
            models.CheckConstraint(condition=Q(instrument_test_code__regex=r"^[A-Z][A-Z0-9_-]{0,31}$"),
                                   name="lab_analyzer_mapping_code_shape"),
            models.CheckConstraint(condition=(Q(unit__isnull=True, instrument_unit="")
                                               | (Q(unit__isnull=False) & ~Q(instrument_unit=""))),
                                   name="lab_analyzer_mapping_unit_shape"),
        ]


class LabAnalyzerReviewAttempt(CatalogueRecord):
    class Status(models.TextChoices):
        VALIDATED = "validated", "Validated"
        QUARANTINED = "quarantined", "Quarantined"

    message = models.ForeignKey(LabAnalyzerMessage, on_delete=models.PROTECT, related_name="reviews")
    number = models.PositiveIntegerField()
    specimen = models.ForeignKey("LabSpecimen", null=True, on_delete=models.PROTECT)
    status = models.CharField(max_length=12, choices=Status.choices)
    reason = models.CharField(max_length=40, blank=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["message", "number"], name="lab_analyzer_review_number"),
            models.CheckConstraint(condition=Q(status="validated", specimen__isnull=False, reason="")
                                   | (Q(status="quarantined") & ~Q(reason="")),
                                   name="lab_analyzer_review_outcome"),
        ]


class LabAnalyzerCandidate(CatalogueRecord):
    attempt = models.ForeignKey(LabAnalyzerReviewAttempt, on_delete=models.PROTECT, related_name="candidates")
    wire_index = models.PositiveSmallIntegerField()
    mapping = models.ForeignKey(LabAnalyzerMapping, on_delete=models.PROTECT)
    assignment = models.ForeignKey("LabSpecimenAssignment", on_delete=models.PROTECT)

    class Meta:
        ordering = ["wire_index"]
        constraints = [
            models.UniqueConstraint(fields=["attempt", "wire_index"], name="lab_analyzer_review_position"),
            models.CheckConstraint(condition=Q(wire_index__lt=48), name="lab_analyzer_review_position_bounds"),
        ]


class LabAnalyzerImport(CatalogueRecord):
    message = models.OneToOneField(LabAnalyzerMessage, on_delete=models.PROTECT, related_name="promotion")
    attempt = models.OneToOneField(LabAnalyzerReviewAttempt, on_delete=models.PROTECT, related_name="promotion")
