import uuid

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.db.models import Q

from .audit_context import get_current_user_id
from .tenant_context import TenantScopedManager, get_current_tenant_id

# UHID prefix: one letter and two digits, e.g. A01 (see apps.patients.uhid).
GROUP_CODE_PATTERN = r"^[A-Z][0-9]{2}$"
# Fiscal year in BS, e.g. 2083-84.
FISCAL_YEAR_PATTERN = r"^[0-9]{4}-[0-9]{2}$"


class TimeStampedModel(models.Model):
    """Abstract base for records that need creation and update timestamps."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class AuditedModel(TimeStampedModel):
    """Abstract base: who created / changed a row, and when."""

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="+",
        editable=False,
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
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


class SubscriptionPlan(AuditedModel):
    """Commercial SaaS tier controlling capacity limits and unlocked module phases."""

    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=120)
    max_facilities = models.PositiveIntegerField(default=1)
    max_staff = models.PositiveIntegerField(default=50)
    allowed_phases = models.JSONField(default=list)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["max_facilities", "code"]

    def __str__(self):
        return f"{self.code} ({self.name})"


class Tenant(AuditedModel):
    """SaaS customer organisation (hospital group) owning facilities, users, and records."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        TRIAL = "trial", "Trial"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    slug = models.SlugField(max_length=60, unique=True)
    name = models.CharField(max_length=200)
    plan = models.ForeignKey(
        SubscriptionPlan, null=True, blank=True, on_delete=models.PROTECT, related_name="tenants"
    )
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    default_group_code = models.CharField(
        max_length=10,
        default="A01",
        validators=[RegexValidator(GROUP_CODE_PATTERN, "Use one capital letter and two digits, e.g. A01.")],
    )
    country_settings = models.JSONField(default=dict)

    class Meta:
        ordering = ["slug"]

    def __str__(self):
        return f"{self.slug} - {self.name}"


class TenantModuleEntitlement(AuditedModel):
    """SaaS plan entitlement per tenant and module. Facilities can only enable entitled modules."""

    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="module_entitlements")
    module = models.ForeignKey("Module", on_delete=models.CASCADE, related_name="tenant_entitlements")
    is_entitled = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["tenant", "module"], name="uniq_tenant_module_entitlement"),
        ]
        ordering = ["module__sort_order"]

    def __str__(self):
        state = "entitled" if self.is_entitled else "locked"
        return f"{self.tenant.slug}/{self.module_id} {state}"


class Facility(AuditedModel):
    """A hospital or branch. group_code is shared by all branches of one
    group and is the UHID prefix (one UHID per person across branches)."""

    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="facilities")
    code = models.CharField(max_length=10, unique=True)
    name = models.CharField(max_length=200)
    group_code = models.CharField(
        max_length=10,
        validators=[RegexValidator(GROUP_CODE_PATTERN, "Use one capital letter and two digits, e.g. A01.")],
    )
    is_active = models.BooleanField(default=True)

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        verbose_name_plural = "facilities"
        ordering = ["code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(group_code__regex=GROUP_CODE_PATTERN),
                name="facility_group_code_format",
            ),
        ]

    def _fill_tenant(self):
        if self.tenant_id is None:
            active_id = get_current_tenant_id()
            if active_id:
                self.tenant_id = active_id
            else:
                from .tenants import get_default_tenant
                self.tenant = get_default_tenant()

    def clean_fields(self, exclude=None):
        if not exclude or "tenant" not in exclude:
            self._fill_tenant()
        super().clean_fields(exclude=exclude)

    def save(self, *args, **kwargs):
        self._fill_tenant()
        return super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.code} - {self.name}"


class Department(AuditedModel):
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="departments")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="departments")
    code = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    is_clinical = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        ordering = ["facility__code", "code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="uniq_department_code_per_facility"),
        ]

    def save(self, *args, **kwargs):
        if self.tenant_id is None and self.facility_id:
            self.tenant_id = self.facility.tenant_id
        return super().save(*args, **kwargs)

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


class Module(models.Model):
    """One switchable product area (report 3.5). Rows are seeded from catalog."""

    code = models.CharField(max_length=40, primary_key=True)
    name = models.CharField(max_length=120)
    domain = models.CharField(max_length=40)
    phase = models.CharField(max_length=4)
    always_on = models.BooleanField(default=False)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "code"]

    def __str__(self):
        return f"{self.code} ({self.name})"


class FacilityModule(AuditedModel):
    """Per-facility on/off switch for a module. Admin cannot be turned off."""

    facility = models.ForeignKey(Facility, on_delete=models.CASCADE, related_name="module_flags")
    module = models.ForeignKey(Module, on_delete=models.CASCADE, related_name="facility_flags")
    is_enabled = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility", "module"], name="uniq_facility_module"),
        ]
        ordering = ["module__sort_order"]

    def __str__(self):
        state = "on" if self.is_enabled else "off"
        return f"{self.facility.code}/{self.module_id} {state}"


class ImmutableAuditQuerySet(models.QuerySet):
    def bulk_create(self, objs, *args, **kwargs):
        raise ValueError("Audit records must be created individually.")

    def update(self, **kwargs):
        raise ValueError("Security audit records are immutable.")

    def delete(self):
        raise ValueError("Security audit records cannot be deleted.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise ValueError("Security audit records are immutable.")


class SecurityAuditEvent(models.Model):
    """Append-only security event metadata. Never place credentials or PHI here."""

    class Result(models.TextChoices):
        SUCCESS = "success", "Success"
        FAILURE = "failure", "Failure"

    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="security_audit_events",
    )
    tenant = models.ForeignKey(
        Tenant, null=True, blank=True, on_delete=models.PROTECT, related_name="security_audit_events"
    )
    facility = models.ForeignKey(
        Facility, null=True, blank=True, on_delete=models.PROTECT, related_name="security_audit_events"
    )
    action = models.CharField(max_length=80)
    resource_type = models.CharField(max_length=80, blank=True)
    resource_id = models.CharField(max_length=80, blank=True)
    result = models.CharField(max_length=12, choices=Result.choices)
    remote_addr = models.GenericIPAddressField(null=True, blank=True)
    metadata = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = ImmutableAuditQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-pk"]
        indexes = [models.Index(fields=["facility", "-created_at", "-id"], name="audit_facility_time_idx")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("Security audit records are immutable.")
        if self.tenant_id is None:
            if self.facility_id:
                self.tenant_id = self.facility.tenant_id
            else:
                self.tenant_id = get_current_tenant_id()
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Security audit records cannot be deleted.")


class LifecycleConfirmation(models.Model):
    """Short lived authorization for a specifically approved lifecycle policy."""

    token_digest = models.CharField(max_length=64, unique=True, editable=False)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, null=True)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, null=True)
    action = models.CharField(max_length=80)
    resource_type = models.CharField(max_length=80)
    resource_id = models.CharField(max_length=100)
    state_digest = models.CharField(max_length=64)
    reason_digest = models.CharField(max_length=64)
    authenticated_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True)
