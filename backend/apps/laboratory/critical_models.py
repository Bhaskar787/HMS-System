"""Immutable synthetic critical assessments and communication history."""
from django.conf import settings
from django.db import models
from django.db.models import Q

from .models import CatalogueRecord


class LabCriticalNotification(CatalogueRecord):
    class Assessment(models.TextChoices):
        WITHIN = "within_limits", "Within configured limits"
        MATCHED = "critical_matched", "Critical rule matched"
        UNAVAILABLE = "assessment_unavailable", "Critical assessment unavailable"
        AMBIGUOUS = "ambiguous_rule", "Ambiguous critical rule"

    class Basis(models.TextChoices):
        MATCHED_RULE = "pinned_rule", "Published pinned rule"
        NO_RULE = "missing_rule", "No applicable approved rule"
        CONTEXT = "invalid_context", "Unavailable observation or specimen context"
        MULTIPLE = "multiple_rules", "Multiple applicable pinned rules"

    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    order = models.ForeignKey("laboratory.LabOrder", on_delete=models.PROTECT, related_name="critical_notifications")
    ordered_test = models.ForeignKey("laboratory.LabOrderedTest", on_delete=models.PROTECT, related_name="+")
    result_set = models.ForeignKey("laboratory.LabResultSet", on_delete=models.PROTECT, related_name="critical_notifications")
    observation = models.OneToOneField("laboratory.LabObservation", on_delete=models.PROTECT, related_name="critical_assessment")
    rule = models.ForeignKey("laboratory.LabReferenceRule", on_delete=models.PROTECT, null=True, related_name="+")
    recipient = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, null=True, related_name="+")
    predecessor = models.ForeignKey("self", on_delete=models.PROTECT, null=True, related_name="successor_assessments")
    sealed_revision = models.PositiveIntegerField()
    assessment = models.CharField(max_length=24, choices=Assessment)
    basis = models.CharField(max_length=16, choices=Basis)
    evaluator_version = models.PositiveSmallIntegerField(default=1, editable=False)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["facility", "department", "-created_at"], name="lab_critical_worklist")]
        constraints = [
            models.CheckConstraint(condition=Q(sealed_revision__gte=2, evaluator_version=1),
                                   name="lab_critical_sealed_revision"),
            models.CheckConstraint(condition=(
                Q(assessment__in=["within_limits", "critical_matched"], rule__isnull=False, basis="pinned_rule")
                | Q(assessment="assessment_unavailable", rule__isnull=True, basis__in=["missing_rule", "invalid_context"])
                | Q(assessment="ambiguous_rule", rule__isnull=True, basis="multiple_rules")
            ), name="lab_critical_assessment_basis"),
        ]


class LabCriticalEvent(CatalogueRecord):
    class Kind(models.TextChoices):
        COMMUNICATED = "communicated", "Synthetic in-app delivery recorded"
        FAILED = "failed", "Synthetic delivery failed"
        RECIPIENT_UNRESOLVED = "recipient_unresolved", "Recipient unavailable"
        ACKNOWLEDGED = "acknowledged", "Recipient acknowledged"
        RETURNED = "returned", "Revision returned"
        SUPERSEDED = "superseded", "Revision superseded"
        INVALIDATED = "invalidated", "Pinned specimen invalidated"

    notification = models.ForeignKey(LabCriticalNotification, on_delete=models.PROTECT, related_name="events")
    kind = models.CharField(max_length=24, choices=Kind)
    sequence = models.PositiveIntegerField()
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recipient = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, null=True, related_name="+")
    review_decision = models.ForeignKey("laboratory.LabReviewDecision", on_delete=models.PROTECT, null=True, related_name="+")
    replacement = models.ForeignKey("laboratory.LabResultSet", on_delete=models.PROTECT, null=True, related_name="+")
    specimen_event = models.ForeignKey("laboratory.LabSpecimenEvent", on_delete=models.PROTECT, null=True, related_name="+")
    idempotency_key = models.CharField(max_length=128, null=True, editable=False)
    scenario = models.CharField(max_length=12, blank=True, editable=False)

    class Meta:
        ordering = ["-sequence"]
        constraints = [
            models.UniqueConstraint(fields=["notification", "sequence"], name="lab_critical_event_sequence"),
            models.UniqueConstraint(
                fields=["notification", "kind"], condition=Q(kind__in=[
                    "communicated", "acknowledged", "returned", "superseded", "invalidated",
                ]), name="lab_critical_one_terminal_event",
            ),
            models.UniqueConstraint(fields=["actor", "idempotency_key"], condition=Q(idempotency_key__isnull=False),
                                    name="lab_critical_command_key"),
            models.CheckConstraint(condition=Q(sequence__gte=1), name="lab_critical_positive_sequence"),
            models.CheckConstraint(condition=(
                Q(kind__in=["communicated", "failed"], recipient__isnull=False, scenario__in=["delivered", "failed"],
                  idempotency_key__isnull=False, review_decision__isnull=True, replacement__isnull=True,
                  specimen_event__isnull=True)
                | Q(kind="recipient_unresolved", recipient__isnull=True, scenario__in=["delivered", "failed"],
                    idempotency_key__isnull=False, review_decision__isnull=True, replacement__isnull=True,
                    specimen_event__isnull=True)
                | Q(kind="acknowledged", recipient__isnull=False, scenario="", idempotency_key__isnull=False,
                    review_decision__isnull=True, replacement__isnull=True, specimen_event__isnull=True)
                | (
                    Q(recipient__isnull=True, scenario="", idempotency_key__isnull=True)
                    & (Q(kind="returned", review_decision__isnull=False, replacement__isnull=True, specimen_event__isnull=True)
                       | Q(kind="superseded", review_decision__isnull=True, replacement__isnull=False, specimen_event__isnull=True)
                       | Q(kind="invalidated", review_decision__isnull=True, replacement__isnull=True, specimen_event__isnull=False))
                )
            ), name="lab_critical_event_shape"),
        ]
