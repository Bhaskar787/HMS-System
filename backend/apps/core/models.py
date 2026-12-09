from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

from .audit_context import get_current_user_id

# UHID prefix: one letter and two digits, e.g. A01 (see apps.patients.uhid).
GROUP_CODE_PATTERN = r"^[A-Z][0-9]{2}$"
# Fiscal year in BS, e.g. 2083-84.
FISCAL_YEAR_PATTERN = r"^[0-9]{4}-[0-9]{2}$"


class AuditedModel(models.Model):
    """Abstract base: who created / changed a row, and when."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        editable=False,
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        editable=False,
    )

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        """Fill created_by / updated_by from the acting user (see
        apps.core.audit_context). Rows saved outside a request keep NULL."""
        update_fields = kwargs.get("update_fields")
        user_id = get_current_user_id()
        if user_id is not None:
            if self._state.adding and self.created_by_id is None:
                self.created_by_id = user_id
            self.updated_by_id = user_id
            if update_fields:
                kwargs["update_fields"] = {*update_fields, "updated_by"}
        if update_fields:
            kwargs["update_fields"] = {*kwargs["update_fields"], "updated_at"}
        super().save(*args, **kwargs)


class Facility(AuditedModel):
    """A hospital or branch. group_code is shared by all branches of one
    group and is the UHID prefix (one UHID per person across branches)."""

    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=200)
    group_code = models.CharField(
        max_length=10,
        validators=[RegexValidator(GROUP_CODE_PATTERN, "Use one capital letter and two digits, e.g. A01.")],
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "facilities"
        ordering = ["code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(group_code__regex=GROUP_CODE_PATTERN),
                name="facility_group_code_format",
            ),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"


class Department(AuditedModel):
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="departments")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    is_clinical = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["facility__code", "code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="uniq_department_code_per_facility"),
        ]

    def __str__(self):
        return f"{self.facility.code}/{self.code} {self.name}"


class Province(AuditedModel):
    name = models.CharField(max_length=100, unique=True)
    name_local = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class District(AuditedModel):
    province = models.ForeignKey(Province, on_delete=models.PROTECT, related_name="districts")
    name = models.CharField(max_length=100)
    name_local = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["province", "name"], name="uniq_district_per_province"),
        ]

    def __str__(self):
        return self.name


class LocalLevel(AuditedModel):
    """Municipality-level unit. The ward number is stored on the address."""

    class Kind(models.TextChoices):
        METROPOLITAN = "metropolitan", "Metropolitan city"
        SUB_METROPOLITAN = "sub_metropolitan", "Sub-metropolitan city"
        MUNICIPALITY = "municipality", "Municipality"
        RURAL_MUNICIPALITY = "rural_municipality", "Rural municipality"

    district = models.ForeignKey(District, on_delete=models.PROTECT, related_name="local_levels")
    name = models.CharField(max_length=150)
    name_local = models.CharField(max_length=150, blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices)
    ward_count = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["district", "name"], name="uniq_local_level_per_district"),
        ]

    def __str__(self):
        return self.name


class NumberSeries(AuditedModel):
    """Gap-free counter. One row per (scope, series_type, fiscal_year).

    scope is the facility group code for UHID (group-wide numbering) or the
    facility code for per-facility series such as invoices.
    fiscal_year is "" for series that never reset.
    """

    scope = models.CharField(max_length=20)
    series_type = models.CharField(max_length=20)
    fiscal_year = models.CharField(
        max_length=9,
        blank=True,
        default="",
        validators=[RegexValidator(FISCAL_YEAR_PATTERN, "Use the form 2083-84.")],
    )
    current_value = models.PositiveBigIntegerField(default=0)

    class Meta:
        verbose_name_plural = "number series"
        constraints = [
            models.CheckConstraint(
                condition=Q(fiscal_year="") | Q(fiscal_year__regex=FISCAL_YEAR_PATTERN),
                name="number_series_fiscal_year_format",
            ),
            models.CheckConstraint(
                condition=~Q(scope="") & ~Q(series_type=""),
                name="number_series_scope_and_type_set",
            ),
            models.UniqueConstraint(
                fields=["scope", "series_type", "fiscal_year"], name="uniq_number_series"
            ),
        ]

    def __str__(self):
        return f"{self.scope}/{self.series_type}/{self.fiscal_year or '-'} = {self.current_value}"