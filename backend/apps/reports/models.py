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


class SavedReportTemplate(ReportsRecord):
    """Facility-saved drag-and-drop custom report builder configuration."""

    class DataSource(models.TextChoices):
        CENSUS = "census", "Operational census"
        COLLECTIONS = "collections", "Cashier collections"
        UNBILLED = "unbilled", "Unbilled services audit"
        DIAGNOSTICS = "diagnostics", "Pending diagnostics"
        STOCK_ALERTS = "stock_alerts", "Stock expiry & reorder alerts"
        CLAIMS = "claims", "Insurance claims"
        FINANCE = "finance", "Finance GL journals"

    name = models.CharField(max_length=120)
    data_source = models.CharField(max_length=30, choices=DataSource.choices)
    columns_json = models.JSONField(default=list)
    filters_json = models.JSONField(default=dict)
    sort_by = models.CharField(max_length=64, blank=True)
    sort_dir = models.CharField(max_length=4, default="asc")
    is_shared = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "name"], name="reports_template_name_unique"),
            models.CheckConstraint(condition=filled("name"), name="reports_template_named"),
            models.CheckConstraint(condition=Q(sort_dir__in=["asc", "desc"]), name="reports_template_sort_dir"),
        ]


class ReportDigestSchedule(ReportsRecord):
    """Scheduled recurring email digest tied to a custom template or built-in report."""

    class Frequency(models.TextChoices):
        DAILY = "daily", "Daily"
        WEEKLY = "weekly", "Weekly"
        MONTHLY = "monthly", "Monthly"

    name = models.CharField(max_length=120)
    template = models.ForeignKey(
        SavedReportTemplate, null=True, blank=True, on_delete=models.SET_NULL, related_name="digests"
    )
    report_key = models.CharField(max_length=30, blank=True)
    frequency = models.CharField(max_length=12, choices=Frequency.choices, default=Frequency.DAILY)
    send_hour_nepal = models.PositiveSmallIntegerField(default=7)
    recipients_json = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)
    last_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["name", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=filled("name"), name="reports_digest_named"),
            models.CheckConstraint(
                condition=Q(send_hour_nepal__gte=0, send_hour_nepal__lte=23),
                name="reports_digest_valid_hour",
            ),
            models.CheckConstraint(
                condition=Q(template__isnull=False) | filled("report_key"),
                name="reports_digest_target_present",
            ),
        ]


class ReportDigestRun(AppendOnlyReportsRecord):
    """Immutable delivery log for each scheduled or manual report digest email."""

    class Status(models.TextChoices):
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    schedule = models.ForeignKey(ReportDigestSchedule, on_delete=models.PROTECT, related_name="runs")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.SENT)
    recipient_count = models.PositiveIntegerField(default=0)
    subject = models.CharField(max_length=200)
    body_preview = models.TextField(blank=True)
    error_message = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-created_at"]
