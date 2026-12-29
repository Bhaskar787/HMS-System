"""Append-only independent decisions on a sealed laboratory observation snapshot."""
from django.conf import settings
from django.db import models
from django.db.models import Q

from .models import CatalogueRecord


class LabReviewDecision(CatalogueRecord):
    class Action(models.TextChoices):
        VERIFY = "verify", "Independently verified"
        AUTHORIZE = "authorize", "Clinically authorized"
        RETURN = "return", "Returned for correction"

    class Role(models.TextChoices):
        TECHNOLOGIST = "Lab technologist", "Lab technologist"
        PATHOLOGIST = "Pathologist", "Pathologist"

    class Reason(models.TextChoices):
        SYNTHETIC_VALUE_CHECK = "synthetic_value_check", "Synthetic value requires correction"
        SYNTHETIC_CONTEXT_CHECK = "synthetic_context_check", "Synthetic specimen or reference context requires correction"

    result_set = models.ForeignKey("laboratory.LabResultSet", on_delete=models.PROTECT, related_name="review_decisions")
    result_number = models.PositiveIntegerField()
    sealed_revision = models.PositiveIntegerField()
    sequence = models.PositiveSmallIntegerField()
    action = models.CharField(max_length=12, choices=Action)
    reviewer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    practitioner = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    professional_role = models.CharField(max_length=20, choices=Role)
    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=32, choices=Reason, blank=True)
    idempotency_key = models.CharField(max_length=128, editable=False)

    class Meta:
        ordering = ["-sequence", "id"]
        constraints = [
            models.UniqueConstraint(fields=["result_set", "sequence"], name="lab_review_sequence"),
            models.UniqueConstraint(fields=["result_set", "action"], name="lab_review_action"),
            models.UniqueConstraint(fields=["facility", "reviewer", "idempotency_key"], name="lab_review_idempotency"),
            models.CheckConstraint(condition=Q(result_number__gte=1, sealed_revision__gte=2),
                                   name="lab_review_sealed_version"),
            models.CheckConstraint(condition=(
                Q(sequence=1, professional_role="Lab technologist", action="verify", reason="")
                | Q(sequence=2, professional_role="Pathologist", action="authorize", reason="")
                | (
                    Q(action="return", reason__in=["synthetic_value_check", "synthetic_context_check"])
                    & (Q(sequence=1, professional_role="Lab technologist")
                       | Q(sequence=2, professional_role="Pathologist"))
                )
            ), name="lab_review_decision_shape"),
        ]
