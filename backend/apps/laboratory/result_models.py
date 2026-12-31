"""Manual revision snapshots and exact laboratory observation provenance."""
from django.conf import settings
from django.db import models
from django.db.models import Q

from .models import CatalogueRecord


class LabResultSet(CatalogueRecord):
    class State(models.TextChoices):
        WORKING = "working", "Working"
        SUBMITTED = "submitted", "Submitted for verification"
        VERIFIED = "verified", "Independently verified"
        AUTHORIZED = "authorized", "Clinically authorized"
        RETURNED = "returned", "Returned for correction"

    class FollowUp(models.TextChoices):
        UPDATE = "update", "Later result after a preliminary one"
        AMENDMENT = "amendment", "Amendment of a final result"

    ordered_test = models.ForeignKey("laboratory.LabOrderedTest", on_delete=models.PROTECT, related_name="result_sets")
    test_version = models.ForeignKey("laboratory.LabTestVersion", on_delete=models.PROTECT, related_name="+")
    number = models.PositiveIntegerField()
    revision = models.PositiveIntegerField(default=1)
    review_version = models.PositiveSmallIntegerField(default=0)
    supersedes = models.OneToOneField("self", on_delete=models.PROTECT, null=True, related_name="successor")
    state = models.CharField(max_length=12, choices=State, default=State.WORKING)
    source = models.CharField(max_length=12, default="manual", editable=False)
    # Set when an authorized culture or histopathology result is still current. That older
    # result stays in force until this one is authorized.
    follow_up = models.CharField(max_length=9, choices=FollowUp, blank=True, default="", editable=False)
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    submitted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    submitted_at = models.DateTimeField(null=True)
    invalidated_by = models.ForeignKey("laboratory.LabSpecimenEvent", on_delete=models.PROTECT, null=True,
                                       related_name="invalidated_results")

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["ordered_test", "number"], name="lab_result_number"),
            models.UniqueConstraint(fields=["ordered_test"], condition=Q(invalidated_by__isnull=True, follow_up="") & ~Q(state="returned"),
                                    name="lab_result_one_current"),
            models.UniqueConstraint(fields=["ordered_test"], condition=Q(
                invalidated_by__isnull=True, state__in=["working", "submitted", "verified"]), name="lab_result_one_open"),
            models.CheckConstraint(condition=Q(number__gte=1, revision__gte=1, source="manual"),
                                   name="lab_result_revision_source"),
            models.CheckConstraint(condition=(
                Q(state="working", review_version=0, submitted_at__isnull=True, submitted_by__isnull=True)
                | (
                    Q(submitted_at__isnull=False, submitted_by__isnull=False)
                    & (Q(state="submitted", review_version=0) | Q(state="verified", review_version=1)
                       | Q(state="authorized", review_version=2) | Q(state="returned", review_version__in=[1, 2]))
                )
            ), name="lab_result_submission"),
        ]


class LabObservation(CatalogueRecord):
    class Availability(models.TextChoices):
        OBSERVED = "observed", "Observed"
        UNAVAILABLE = "unavailable", "Unavailable"

    class UnavailableReason(models.TextChoices):
        SYNTHETIC_UNAVAILABLE = "synthetic_unavailable", "Synthetic observation unavailable"

    class ReferenceStatus(models.TextChoices):
        MATCHED = "matched", "One approved reference rule"
        MISSING = "missing", "No complete reference context"
        AMBIGUOUS = "ambiguous", "Multiple applicable reference rules"
        NOT_APPLICABLE = "not_applicable", "Not applicable"

    result_set = models.ForeignKey(LabResultSet, on_delete=models.PROTECT, related_name="observations")
    parameter = models.ForeignKey("laboratory.LabParameter", on_delete=models.PROTECT, related_name="+")
    generation = models.PositiveIntegerField()
    analyzer_candidate = models.ForeignKey("laboratory.LabAnalyzerCandidate", null=True, on_delete=models.PROTECT)
    availability = models.CharField(max_length=12, choices=Availability, default=Availability.OBSERVED)
    unavailable_reason = models.CharField(max_length=24, choices=UnavailableReason, blank=True)
    value_type = models.CharField(max_length=7)
    numeric_value = models.DecimalField(max_digits=20, decimal_places=8, null=True)
    numeric_literal = models.CharField(max_length=24, blank=True)
    coded_value = models.CharField(max_length=32, blank=True)
    text_value = models.CharField(max_length=1000, blank=True)
    unit = models.ForeignKey("laboratory.LabUnit", on_delete=models.PROTECT, null=True, related_name="+")
    reference_status = models.CharField(max_length=16, choices=ReferenceStatus)
    reference_rule = models.ForeignKey("laboratory.LabReferenceRule", on_delete=models.PROTECT, null=True,
                                       related_name="result_observations")

    class Meta:
        ordering = ["parameter__position", "id"]
        constraints = [
            models.UniqueConstraint(fields=["result_set", "generation", "parameter"], name="lab_observation_slot"),
            models.CheckConstraint(condition=Q(generation__gte=2, value_type__in=["decimal", "coded", "text"]),
                                   name="lab_observation_generation"),
            models.CheckConstraint(condition=(
                Q(availability="unavailable", unavailable_reason="synthetic_unavailable", numeric_value__isnull=True,
                  numeric_literal="", coded_value="", text_value="", unit__isnull=True, reference_status="not_applicable")
                | (Q(availability="observed", unavailable_reason="") & (
                    (Q(value_type="decimal", numeric_value__isnull=False, coded_value="", text_value="")
                     & ~Q(numeric_literal=""))
                    | (Q(value_type="coded", numeric_value__isnull=True, numeric_literal="", text_value="",
                         unit__isnull=True) & ~Q(coded_value=""))
                    | (Q(value_type="text", numeric_value__isnull=True, numeric_literal="", coded_value="",
                         unit__isnull=True) & ~Q(text_value=""))
                ))
            ), name="lab_observation_typed_value"),
            models.CheckConstraint(condition=(
                Q(reference_status="matched", reference_rule__isnull=False)
                | Q(reference_status__in=["missing", "ambiguous", "not_applicable"], reference_rule__isnull=True)
            ), name="lab_observation_reference"),
        ]


class LabObservationSample(CatalogueRecord):
    result_set = models.ForeignKey(LabResultSet, on_delete=models.PROTECT, related_name="sample_links")
    # A null observation records the accepted baseline pinned when the result set opened.
    observation = models.ForeignKey(LabObservation, on_delete=models.PROTECT, null=True, related_name="sample_links")
    assignment = models.ForeignKey("laboratory.LabSpecimenAssignment", on_delete=models.PROTECT,
                                   related_name="result_sample_links")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["result_set", "assignment"], condition=Q(observation__isnull=True),
                                    name="lab_result_baseline_sample"),
            models.UniqueConstraint(fields=["observation", "assignment"], name="lab_observation_sample_unique"),
        ]
