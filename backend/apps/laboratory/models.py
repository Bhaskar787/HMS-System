"""Versioned laboratory master data. Lifecycle writes go through services."""
import uuid

from django.conf import settings
from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField, RangeOperators
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import F, Q

from apps.core.models import AuditedModel

CODE_PATTERN = r"^[A-Z0-9][A-Z0-9_-]{0,31}$"
validate_code = RegexValidator(CODE_PATTERN, "Use up to 32 ASCII letters, digits, underscores or hyphens.")


class CatalogueRecord(AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class FacilityCodeRecord(CatalogueRecord):
    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT)
    code = models.CharField(max_length=32, validators=[validate_code])

    class Meta:
        abstract = True
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="lab_%(class)s_scope_code"),
            models.CheckConstraint(condition=Q(code__regex=CODE_PATTERN), name="lab_%(class)s_code_format"),
        ]


class LabCategory(FacilityCodeRecord):
    revision = models.PositiveIntegerField(default=1)
    name = models.CharField(max_length=120)

    class Meta(FacilityCodeRecord.Meta):
        ordering = ["code"]


class LabUnit(FacilityCodeRecord):
    revision = models.PositiveIntegerField(default=1)
    symbol = models.CharField(max_length=40)
    standard_code = models.CharField(max_length=64, blank=True)

    class Meta(FacilityCodeRecord.Meta):
        ordering = ["code"]


class LabTest(FacilityCodeRecord):
    class Kind(models.TextChoices):
        SINGLE = "single", "Individual test"
        PANEL = "panel", "Flat panel"

    class Specialty(models.TextChoices):
        CULTURE = "culture", "Microbiology culture"
        HISTOPATHOLOGY = "histopathology", "Histopathology"

    kind = models.CharField(max_length=6, choices=Kind)
    # Structured results for these tests live in apps.microbiology. Fixed when the test is created.
    specialty = models.CharField(max_length=14, choices=Specialty, blank=True, default="")

    class Meta(FacilityCodeRecord.Meta):
        ordering = ["code"]
        constraints = FacilityCodeRecord.Meta.constraints + [
            models.CheckConstraint(condition=Q(kind__in=["single", "panel"]), name="lab_test_kind"),
            models.CheckConstraint(condition=Q(specialty="") | Q(specialty__in=["culture", "histopathology"], kind="single"),
                                   name="lab_test_specialty"),
        ]


class LabTestVersion(CatalogueRecord):
    test = models.ForeignKey(LabTest, on_delete=models.PROTECT, related_name="versions")
    number = models.PositiveIntegerField()
    revision = models.PositiveIntegerField(default=1)
    name = models.CharField(max_length=160)
    category = models.ForeignKey(LabCategory, on_delete=models.PROTECT)
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT)
    method = models.CharField(max_length=32, validators=[validate_code], blank=True)
    instructions = models.CharField(max_length=1000, blank=True)
    draft_contributors = models.JSONField(default=list, editable=False)
    effective_from = models.DateField(null=True, blank=True)
    effective_until = models.DateField(null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    retired_at = models.DateTimeField(null=True, blank=True)
    retired_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    retirement_reason = models.CharField(max_length=32, blank=True)

    class Meta:
        ordering = ["-number"]
        constraints = [
            models.UniqueConstraint(fields=["test", "number"], name="lab_test_version_number"),
            models.CheckConstraint(condition=Q(number__gte=1, revision__gte=1), name="lab_positive_version"),
            models.CheckConstraint(condition=(
                Q(published_at__isnull=True, published_by__isnull=True, effective_from__isnull=True,
                  effective_until__isnull=True, retired_at__isnull=True)
                | Q(published_at__isnull=False, published_by__isnull=False, effective_from__isnull=False)
            ), name="lab_publication_metadata"),
            models.CheckConstraint(condition=(
                Q(retired_at__isnull=True, retired_by__isnull=True, retirement_reason="")
                | (Q(retired_at__isnull=False, retired_by__isnull=False, effective_until__isnull=False)
                   & ~Q(retirement_reason=""))
            ), name="lab_retirement_metadata"),
            models.CheckConstraint(condition=(
                Q(effective_until__isnull=True) | Q(effective_until__gt=F("effective_from"))
                | Q(retired_at__isnull=False, effective_until=F("effective_from"))
            ), name="lab_version_effective_dates"),
            ExclusionConstraint(
                name="lab_test_effective_exclusion",
                expressions=[
                    ("test", RangeOperators.EQUAL),
                    (models.Func("effective_from", "effective_until", function="DATERANGE",
                                 output_field=DateRangeField()), RangeOperators.OVERLAPS),
                ],
                condition=Q(published_at__isnull=False),
            ),
        ]


class LabPanelMember(CatalogueRecord):
    version = models.ForeignKey(LabTestVersion, on_delete=models.PROTECT, related_name="members")
    member_version = models.ForeignKey(LabTestVersion, on_delete=models.PROTECT, related_name="+")
    position = models.PositiveIntegerField()
    required = models.BooleanField(default=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["version", "member_version"], name="lab_panel_unique_member"),
            models.UniqueConstraint(fields=["version", "position"], name="lab_panel_unique_position"),
            models.CheckConstraint(condition=~Q(version=F("member_version")), name="lab_panel_no_self"),
        ]


class LabParameter(CatalogueRecord):
    class ValueType(models.TextChoices):
        DECIMAL = "decimal", "Decimal"
        CODED = "coded", "Coded qualitative"
        TEXT = "text", "Text"

    version = models.ForeignKey(LabTestVersion, on_delete=models.PROTECT, related_name="parameters")
    code = models.CharField(max_length=32, validators=[validate_code])
    name = models.CharField(max_length=120)
    position = models.PositiveIntegerField()
    required = models.BooleanField(default=True)
    value_type = models.CharField(max_length=7, choices=ValueType)
    unit = models.ForeignKey(LabUnit, on_delete=models.PROTECT, null=True, blank=True)
    precision = models.PositiveSmallIntegerField(null=True, blank=True)
    allowed_values = models.JSONField(default=list, blank=True)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["version", "code"], name="lab_parameter_unique_code"),
            models.UniqueConstraint(fields=["version", "position"], name="lab_parameter_unique_position"),
            models.CheckConstraint(condition=Q(code__regex=CODE_PATTERN), name="lab_parameter_code_format"),
            models.CheckConstraint(condition=(
                Q(value_type="decimal", precision__isnull=False, precision__lte=8, allowed_values=[])
                | Q(value_type__in=["coded", "text"], precision__isnull=True, unit__isnull=True)
            ), name="lab_parameter_value_shape"),
        ]


class LabSpecimenRequirement(CatalogueRecord):
    version = models.ForeignKey(LabTestVersion, on_delete=models.PROTECT, related_name="specimen_requirements")
    code = models.CharField(max_length=32, validators=[validate_code])
    specimen_type = models.CharField(max_length=32, validators=[validate_code])
    container_type = models.CharField(max_length=32, validators=[validate_code])
    method = models.CharField(max_length=32, validators=[validate_code], blank=True)
    instructions = models.CharField(max_length=1000, blank=True)
    sharing_group = models.CharField(max_length=32, validators=[validate_code], blank=True)
    required = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["version", "code"], name="lab_requirement_unique_code"),
            models.CheckConstraint(condition=Q(sharing_group="") | Q(sharing_group__regex=CODE_PATTERN),
                                   name="lab_requirement_sharing_code"),
            models.CheckConstraint(condition=Q(code__regex=CODE_PATTERN, specimen_type__regex=CODE_PATTERN,
                                               container_type__regex=CODE_PATTERN), name="lab_requirement_codes"),
        ]


class LabReferenceRule(CatalogueRecord):
    class Kind(models.TextChoices):
        REFERENCE = "reference", "Reference interval"
        CRITICAL = "critical", "Critical decision limits"

    version = models.ForeignKey(LabTestVersion, on_delete=models.PROTECT, related_name="reference_rules")
    parameter = models.ForeignKey(LabParameter, on_delete=models.PROTECT)
    specimen = models.ForeignKey(LabSpecimenRequirement, on_delete=models.PROTECT)
    unit = models.ForeignKey(LabUnit, on_delete=models.PROTECT, null=True, blank=True)
    kind = models.CharField(max_length=9, choices=Kind)
    method = models.CharField(max_length=32, validators=[validate_code], blank=True)
    effective_from = models.DateField()
    effective_until = models.DateField(null=True, blank=True)
    lower = models.DecimalField(max_digits=20, decimal_places=8, null=True, blank=True)
    upper = models.DecimalField(max_digits=20, decimal_places=8, null=True, blank=True)
    lower_inclusive = models.BooleanField(default=True)
    upper_inclusive = models.BooleanField(default=True)
    coded_values = models.JSONField(default=list, blank=True)
    provenance = models.CharField(max_length=250)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["parameter__code", "specimen__code", "kind", "effective_from", "id"]
        constraints = [
            models.CheckConstraint(condition=Q(kind__in=["reference", "critical"]), name="lab_reference_kind"),
            models.CheckConstraint(condition=(Q(effective_until__isnull=True) | Q(effective_until__gt=F("effective_from"))),
                                   name="lab_reference_dates"),
            models.CheckConstraint(condition=(Q(lower__isnull=True) | Q(upper__isnull=True) | Q(lower__lte=F("upper"))),
                                   name="lab_reference_bounds"),
            models.CheckConstraint(condition=(
                Q(approved_by__isnull=True, approved_at__isnull=True)
                | Q(approved_by__isnull=False, approved_at__isnull=False)
            ), name="lab_reference_approval"),
        ]


# Keep order records in their own domain file while registering them with Django.
from .order_models import LabCommandReceipt, LabOrder, LabOrderedTest  # noqa: E402, F401
from .specimen_models import LabSpecimen, LabSpecimenAssignment, LabSpecimenEvent  # noqa: E402, F401
from .result_models import LabObservation, LabObservationSample, LabResultSet  # noqa: E402, F401
from .review_models import LabReviewDecision  # noqa: E402, F401
from .critical_models import LabCriticalEvent, LabCriticalNotification  # noqa: E402, F401
from .report_models import LabReport, LabReportArtifact, LabReportResult, LabReportVersion  # noqa: E402, F401
from .publication_models import LabReportPublication  # noqa: E402, F401
from .analyzer_models import (  # noqa: E402, F401
    LabAnalyzerCandidate, LabAnalyzerImport, LabAnalyzerIntakeEvent, LabAnalyzerMapping, LabAnalyzerMessage,
    LabAnalyzerReviewAttempt, LabInstrument, LabInstrumentApproval, LabInstrumentCredential,
    LabInstrumentProfile,
)
