from django.conf import settings
from django.db import models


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


class Facility(AuditedModel):
    """A hospital or branch. group_code is shared by all branches of one
    group and is the UHID prefix (one UHID per person across branches)."""

    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=200)
    group_code = models.CharField(max_length=10)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "facilities"
        ordering = ["code"]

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
    fiscal_year = models.CharField(max_length=9, blank=True, default="")
    current_value = models.PositiveBigIntegerField(default=0)

    class Meta:
        verbose_name_plural = "number series"
        constraints = [
            models.UniqueConstraint(
                fields=["scope", "series_type", "fiscal_year"], name="uniq_number_series"
            ),
        ]

    def __str__(self):
        return f"{self.scope}/{self.series_type}/{self.fiscal_year or '-'} = {self.current_value}"
