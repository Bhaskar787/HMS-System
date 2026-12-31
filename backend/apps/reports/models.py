import uuid

from django.db import models
from django.db.models import F, Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel
from apps.core.tenant_context import TenantScopedManagerMixin
from apps.stores.models import TenantOwnedMixin


def filled(name: str) -> Q:
    return ~Q(**{name: ""})


class ReportsRecord(TenantOwnedMixin, AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class AppendOnlyQuerySet(models.QuerySet):
    def _refuse(self, *args, **kwargs):
        raise AppendOnlyError("Report snapshots and HMIS exports are immutable.")

    update = delete = bulk_create = bulk_update = _refuse


class AppendOnlyManager(TenantScopedManagerMixin, models.Manager.from_queryset(AppendOnlyQuerySet)):
    pass


class AppendOnlyReportsRecord(ReportsRecord):
    objects = AppendOnlyManager()
    unscoped = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Report snapshots and HMIS exports are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Report snapshots and HMIS exports are immutable.")


class Dhis2FacilityConfig(ReportsRecord):
    """Facility-configured DHIS2 organisation unit and dataset codes. Never hardcoded."""

    org_unit_code = models.CharField(max_length=60)
    org_unit_name = models.CharField(max_length=200, blank=True)
    data_set_code = models.CharField(max_length=60, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility"], name="reports_dhis2_one_config_per_facility"),
            models.CheckConstraint(condition=filled("org_unit_code"), name="reports_dhis2_org_unit_named"),
        ]


class HmisIndicatorMapping(ReportsRecord):
    """Maps a hospital operational metric to a facility-configured DHIS2 indicator/dataElement."""

    class MetricKey(models.TextChoices):
        OPD_VISITS = "opd_visits", "OPD visits"
        ER_VISITS = "er_visits", "Emergency visits"
        IPD_ADMISSIONS = "ipd_admissions", "IPD admissions"
        IPD_DISCHARGES = "ipd_discharges", "IPD discharges"
        IPD_DEATHS = "ipd_deaths", "Inpatient deaths"
        OT_OPERATIONS = "ot_operations", "OT operations"
        ICU_ADMISSIONS = "icu_admissions", "ICU/HDU current patients"
        LAB_ORDERS = "lab_orders", "Laboratory orders"
        MICRO_CULTURES = "micro_cultures", "Microbiology cultures"

    indicator_key = models.CharField(max_length=40, choices=MetricKey.choices)
    data_element_code = models.CharField(max_length=64)
    category_option_combo = models.CharField(max_length=64, blank=True)
    display_name = models.CharField(max_length=160)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["indicator_key"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "indicator_key"], name="reports_hmis_metric_once"),
            models.CheckConstraint(
                condition=filled("data_element_code") & filled("display_name"),
                name="reports_hmis_mapping_named",
            ),
        ]


class HmisExport(AppendOnlyReportsRecord):
    """Immutable snapshot & DHIS2 dataValueSet export for a reporting period."""

    export_number = models.CharField(max_length=40, editable=False)
    fiscal_year = models.CharField(max_length=7, editable=False)
    period = models.CharField(max_length=20)
    period_start = models.DateField()
    period_end = models.DateField()
    org_unit_code = models.CharField(max_length=60)
    data_set_code = models.CharField(max_length=60, blank=True)
    counts_json = models.JSONField(default=dict)
    payload_json = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "export_number"], name="reports_export_number_unique"),
            models.CheckConstraint(condition=Q(period_end__gte=F("period_start")), name="reports_export_period_valid"),
            models.CheckConstraint(
                condition=filled("export_number") & filled("period") & filled("org_unit_code"),
                name="reports_export_complete",
            ),
        ]
