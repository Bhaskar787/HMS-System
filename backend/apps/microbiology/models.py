"""Structured culture and histopathology findings.

Orders, specimens, review, reports and release all belong to apps.laboratory. A finding is the
structured content of one laboratory result (`LabResultSet`) at one saved revision, so it is
sealed, reviewed, amended and released exactly when that result is.
"""
from django.db import models
from django.db.models import Q

from apps.emergency.models import AppendOnlyRecord, EmergencyRecord as FacilityRecord


class ListEntry(FacilityRecord):
    """One line of a list the hospital keeps itself. The name never changes, because past
    results refer to it: retire a wrong entry and add a new one."""

    code = models.CharField(max_length=32)
    name = models.CharField(max_length=160)
    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="micro_%(class)s_code_unique"),
            models.CheckConstraint(condition=~Q(code="") & ~Q(name=""), name="micro_%(class)s_named"),
        ]


class Organism(ListEntry):
    pass


class Antibiotic(ListEntry):
    pass


class Finding(AppendOnlyRecord):
    generation = models.PositiveIntegerField(help_text="The laboratory result revision this content belongs to.")
    amendment_reason = models.CharField(max_length=500, blank=True)

    class Meta:
        abstract = True
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["result_set", "generation"], name="micro_%(class)s_once_per_revision")]


class CultureFinding(Finding):
    class Stage(models.TextChoices):
        PRELIMINARY = "preliminary", "Preliminary"
        FINAL = "final", "Final"

    class Growth(models.TextChoices):
        GROWTH = "growth", "Growth"
        NO_GROWTH = "no_growth", "No growth"

    result_set = models.ForeignKey("laboratory.LabResultSet", on_delete=models.PROTECT, related_name="culture_findings")
    stage = models.CharField(max_length=11, choices=Stage)
    growth = models.CharField(max_length=9, choices=Growth)
    comment = models.CharField(max_length=1000, blank=True)


class Isolate(AppendOnlyRecord):
    finding = models.ForeignKey(CultureFinding, on_delete=models.PROTECT, related_name="isolates")
    organism = models.ForeignKey(Organism, on_delete=models.PROTECT, related_name="+")
    position = models.PositiveSmallIntegerField()
    quantity = models.CharField(max_length=120, blank=True, help_text="Amount of growth, in the laboratory's own words.")

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(fields=["finding", "position"], name="micro_isolate_position")]


class Susceptibility(AppendOnlyRecord):
    """The category the laboratory staff read and entered. Nothing here is calculated."""

    class Result(models.TextChoices):
        SUSCEPTIBLE = "S", "Susceptible"
        INTERMEDIATE = "I", "Intermediate"
        RESISTANT = "R", "Resistant"

    isolate = models.ForeignKey(Isolate, on_delete=models.PROTECT, related_name="susceptibilities")
    antibiotic = models.ForeignKey(Antibiotic, on_delete=models.PROTECT, related_name="+")
    result = models.CharField(max_length=1, choices=Result)

    class Meta:
        ordering = ["antibiotic__name"]
        constraints = [
            models.UniqueConstraint(fields=["isolate", "antibiotic"], name="micro_susceptibility_once"),
            models.CheckConstraint(condition=Q(result__in=["S", "I", "R"]), name="micro_susceptibility_result"),
        ]


class HistologyFinding(Finding):
    result_set = models.ForeignKey("laboratory.LabResultSet", on_delete=models.PROTECT, related_name="histology_findings")
    gross = models.TextField()
    microscopy = models.TextField()
    diagnosis = models.TextField()
    reported_by = models.ForeignKey(
        "identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+",
        help_text="The pathologist who read the slides. Another pathologist authorizes the result.")


class TissueBlock(AppendOnlyRecord):
    finding = models.ForeignKey(HistologyFinding, on_delete=models.PROTECT, related_name="blocks")
    position = models.PositiveSmallIntegerField()
    number = models.CharField(max_length=40)
    slides = models.CharField(max_length=200, blank=True, help_text="Slide numbers cut from this block.")

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["finding", "number"], name="micro_block_once"),
            models.CheckConstraint(condition=~Q(number=""), name="micro_block_numbered"),
        ]
