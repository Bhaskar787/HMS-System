"""Append-only synthetic issuance, clearance, amendment and withdrawal evidence."""
from django.conf import settings
from django.db import models
from django.db.models import Q

from .models import CatalogueRecord


class LabReportPublication(CatalogueRecord):
    class Action(models.TextChoices):
        ISSUE = "issue", "Synthetic issue"
        DISCLOSE = "disclose", "Synthetic disclosure clearance"
        AMEND = "amend", "Amendment registered"
        WITHDRAW = "withdraw", "Withdrawn"
        INVALIDATE = "invalidate", "Specimen-related invalidation"

    class Reason(models.TextChoices):
        ISSUE = "synthetic_issue", "Synthetic issuance review"
        DISCLOSE = "synthetic_disclosure_review", "Synthetic disclosure review"
        CORRECTION = "synthetic_correction", "Synthetic result correction"
        SAFETY = "synthetic_safety_hold", "Synthetic safety hold"
        IDENTITY = "synthetic_identity_hold", "Synthetic identity hold"

    report = models.ForeignKey("laboratory.LabReport", on_delete=models.PROTECT, related_name="publications")
    version = models.ForeignKey("laboratory.LabReportVersion", on_delete=models.PROTECT, related_name="publications")
    previous_version = models.ForeignKey("laboratory.LabReportVersion", on_delete=models.PROTECT, null=True, related_name="+")
    artifact = models.ForeignKey("laboratory.LabReportArtifact", on_delete=models.PROTECT, null=True, related_name="+")
    specimen_event = models.ForeignKey("laboratory.LabSpecimenEvent", on_delete=models.PROTECT, null=True, related_name="+")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    sequence = models.PositiveIntegerField()
    action = models.CharField(max_length=16, choices=Action)
    reason = models.CharField(max_length=32, choices=Reason, blank=True)
    idempotency_key = models.CharField(max_length=128, null=True, editable=False)

    class Meta:
        ordering = ["-sequence"]
        constraints = [
            models.UniqueConstraint(fields=["report", "sequence"], name="lab_publication_sequence"),
            models.UniqueConstraint(fields=["version", "action"], name="lab_publication_action_once"),
            models.UniqueConstraint(fields=["actor", "idempotency_key"], condition=Q(idempotency_key__isnull=False),
                                    name="lab_publication_command_key"),
            models.CheckConstraint(condition=Q(sequence__gte=1), name="lab_publication_positive_sequence"),
            models.CheckConstraint(condition=(
                Q(action="issue", reason="synthetic_issue", artifact__isnull=False,
                  specimen_event__isnull=True, idempotency_key__isnull=False)
                | Q(action="disclose", reason="synthetic_disclosure_review", artifact__isnull=False,
                    previous_version__isnull=True, specimen_event__isnull=True, idempotency_key__isnull=False)
                | Q(action="amend", reason="synthetic_correction", artifact__isnull=True,
                    previous_version__isnull=False, specimen_event__isnull=True, idempotency_key__isnull=False)
                | Q(action="withdraw", reason__in=["synthetic_safety_hold", "synthetic_identity_hold"],
                    artifact__isnull=True, previous_version__isnull=True, specimen_event__isnull=True,
                    idempotency_key__isnull=False)
                | Q(action="invalidate", reason="", artifact__isnull=True, previous_version__isnull=True,
                    specimen_event__isnull=False, idempotency_key__isnull=True)
            ), name="lab_publication_event_shape"),
        ]
