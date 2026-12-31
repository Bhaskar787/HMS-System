import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel
from apps.core.tenant_context import TenantScopedManagerMixin
from apps.stores.models import TenantOwnedMixin


class HrRecord(TenantOwnedMixin, AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class AppendOnlyQuerySet(models.QuerySet):
    def _refuse(self, *args, **kwargs):
        raise AppendOnlyError("This HR record is append-only.")

    update = delete = bulk_create = bulk_update = _refuse


class AppendOnlyManager(TenantScopedManagerMixin, models.Manager.from_queryset(AppendOnlyQuerySet)):
    pass


class HrAppendOnlyRecord(HrRecord):
    objects = AppendOnlyManager()
    unscoped = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("This HR record is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("This HR record is append-only.")


class CredentialRecord(HrRecord):
    class Council(models.TextChoices):
        NMC = "NMC", "Nepal Medical Council"
        NNC = "NNC", "Nepal Nursing Council"
        NHPC = "NHPC", "Nepal Health Professional Council"
        NPC = "NPC", "Nepal Pharmacy Council"
        OTHER = "other", "Other Council / Board"

    class VerificationStatus(models.TextChoices):
        PENDING = "pending", "Pending verification"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    staff = models.ForeignKey("identity.StaffProfile", on_delete=models.PROTECT, related_name="hr_credentials")
    council = models.CharField(max_length=10, choices=Council.choices)
    council_name = models.CharField(max_length=120, blank=True)
    registration_number = models.CharField(max_length=60)
    issued_date = models.DateField()
    expiry_date = models.DateField(null=True, blank=True)
    verification_status = models.CharField(
        max_length=16, choices=VerificationStatus.choices, default=VerificationStatus.PENDING
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["expiry_date", "staff__staff_code"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "council", "registration_number"],
                name="hr_credential_reg_unique",
            ),
            models.CheckConstraint(
                condition=Q(expiry_date__isnull=True) | Q(expiry_date__gte=models.F("issued_date")),
                name="hr_credential_dates_valid",
            ),
        ]


class ClinicalPrivilege(HrRecord):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        REVOKED = "revoked", "Revoked"

    staff = models.ForeignKey("identity.StaffProfile", on_delete=models.PROTECT, related_name="clinical_privileges")
    privilege_code = models.CharField(max_length=40)
    scope = models.CharField(max_length=160)
    granted_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    valid_from = models.DateField()
    valid_to = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revoke_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-valid_from", "privilege_code"]
        constraints = [
            models.CheckConstraint(
                condition=Q(valid_to__isnull=True) | Q(valid_to__gte=models.F("valid_from")),
                name="hr_privilege_dates_valid",
            ),
            models.CheckConstraint(
                condition=~Q(status="revoked") | ~Q(revoke_reason=""),
                name="hr_revoked_privilege_has_reason",
            ),
        ]


class ShiftTemplate(HrRecord):
    code = models.CharField(max_length=24)
    name = models.CharField(max_length=100)
    start_time = models.TimeField()
    end_time = models.TimeField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["start_time", "code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="hr_shift_code_unique"),
            models.CheckConstraint(condition=~Q(code="") & ~Q(name=""), name="hr_shift_named"),
        ]


class DutyRoster(HrRecord):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        CANCELLED = "cancelled", "Cancelled"

    staff = models.ForeignKey("identity.StaffProfile", on_delete=models.PROTECT, related_name="duty_rosters")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    shift = models.ForeignKey(ShiftTemplate, on_delete=models.PROTECT, related_name="rosters")
    roster_date = models.DateField()
    on_call = models.BooleanField(default=False)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SCHEDULED)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["roster_date", "shift__start_time", "staff__staff_code"]


class AttendanceLog(HrAppendOnlyRecord):
    class Direction(models.TextChoices):
        IN = "in", "Clock in"
        OUT = "out", "Clock out"

    staff = models.ForeignKey("identity.StaffProfile", on_delete=models.PROTECT, related_name="attendance_logs")
    biometric_id = models.CharField(max_length=60, blank=True)
    punch_at = models.DateTimeField()
    direction = models.CharField(max_length=4, choices=Direction.choices)
    source_device = models.CharField(max_length=80)
    idempotency_key = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-punch_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "staff", "punch_at", "direction"],
                name="hr_attendance_unique_punch",
            ),
            models.UniqueConstraint(
                fields=["facility", "idempotency_key"],
                condition=~Q(idempotency_key=""),
                name="hr_attendance_idempotency_unique",
            ),
        ]


class PayrollConfig(HrRecord):
    """Facility-configured payroll parameters. Zero statutory rates are shipped as medical/legal truth."""

    class SsfBase(models.TextChoices):
        BASIC = "basic", "Basic salary"
        GROSS = "gross", "Gross pay"

    currency = models.CharField(max_length=10, default="NPR")
    ssf_base = models.CharField(max_length=10, choices=SsfBase.choices, default=SsfBase.BASIC)
    ssf_employee_percent = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("0.000"))
    ssf_employer_percent = models.DecimalField(max_digits=6, decimal_places=3, default=Decimal("0.000"))
    tax_brackets = models.JSONField(default=list)
    allowance_components = models.JSONField(default=list)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility"], name="hr_one_payroll_config_per_facility"),
            models.CheckConstraint(
                condition=Q(ssf_employee_percent__gte=0) & Q(ssf_employer_percent__gte=0),
                name="hr_payroll_ssf_nonnegative",
            ),
        ]


class PayStructure(HrRecord):
    staff = models.ForeignKey("identity.StaffProfile", on_delete=models.PROTECT, related_name="pay_structures")
    effective_from = models.DateField()
    basic_salary = models.DecimalField(max_digits=14, decimal_places=2)
    allowances = models.JSONField(default=dict)
    deductions = models.JSONField(default=dict)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-effective_from"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "staff", "effective_from"], name="hr_pay_structure_effective_unique"
            ),
            models.CheckConstraint(condition=Q(basic_salary__gte=0), name="hr_basic_salary_nonnegative"),
        ]


class PayRun(HrRecord):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        CALCULATED = "calculated", "Calculated"
        APPROVED = "approved", "Approved"
        FINALISED = "finalised", "Finalised"

    run_number = models.CharField(max_length=40, editable=False)
    period_year = models.PositiveSmallIntegerField()
    period_month = models.PositiveSmallIntegerField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.DRAFT)
    total_gross = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0.00"))
    total_deductions = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0.00"))
    total_net = models.DecimalField(max_digits=16, decimal_places=2, default=Decimal("0.00"))
    calculated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    calculated_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    finalised_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    finalised_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-period_year", "-period_month"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "run_number"], name="hr_payrun_number_unique"),
            models.UniqueConstraint(fields=["facility", "period_year", "period_month"], name="hr_payrun_period_unique"),
            models.CheckConstraint(
                condition=Q(period_month__gte=1) & Q(period_month__lte=12),
                name="hr_payrun_month_valid",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            prev_status = type(self).unscoped.filter(pk=self.pk).values_list("status", flat=True).first()
            if prev_status == self.Status.FINALISED:
                raise AppendOnlyError("A finalised payroll run is immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.status == self.Status.FINALISED:
            raise AppendOnlyError("A finalised payroll run cannot be deleted.")
        return super().delete(*args, **kwargs)


class Payslip(HrRecord):
    payrun = models.ForeignKey(PayRun, on_delete=models.PROTECT, related_name="payslips")
    staff = models.ForeignKey("identity.StaffProfile", on_delete=models.PROTECT, related_name="payslips")
    pay_structure = models.ForeignKey(PayStructure, on_delete=models.PROTECT, related_name="+")
    basic_salary = models.DecimalField(max_digits=14, decimal_places=2)
    allowances_breakdown = models.JSONField(default=dict)
    allowances_total = models.DecimalField(max_digits=14, decimal_places=2)
    gross_pay = models.DecimalField(max_digits=14, decimal_places=2)
    ssf_employee = models.DecimalField(max_digits=14, decimal_places=2)
    ssf_employer = models.DecimalField(max_digits=14, decimal_places=2)
    income_tax = models.DecimalField(max_digits=14, decimal_places=2)
    other_deductions = models.DecimalField(max_digits=14, decimal_places=2)
    total_deductions = models.DecimalField(max_digits=14, decimal_places=2)
    net_pay = models.DecimalField(max_digits=14, decimal_places=2)

    class Meta:
        ordering = ["staff__staff_code"]
        constraints = [
            models.UniqueConstraint(fields=["payrun", "staff"], name="hr_payslip_unique_staff_run"),
        ]

    def save(self, *args, **kwargs):
        if self.payrun_id and PayRun.unscoped.filter(pk=self.payrun_id, status=PayRun.Status.FINALISED).exists():
            raise AppendOnlyError("Payslips in a finalised payrun are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        if self.payrun_id and PayRun.unscoped.filter(pk=self.payrun_id, status=PayRun.Status.FINALISED).exists():
            raise AppendOnlyError("Payslips in a finalised payrun cannot be deleted.")
        return super().delete(*args, **kwargs)


class StaffClearance(HrRecord):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        CLEARED = "cleared", "Cleared"

    staff = models.ForeignKey("identity.StaffProfile", on_delete=models.PROTECT, related_name="clearances")
    initiated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    initiated_at = models.DateTimeField()
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.IN_PROGRESS)
    privileges_revoked = models.BooleanField(default=False)
    handover_completed = models.BooleanField(default=False)
    assets_returned = models.BooleanField(default=False)
    accounts_settled = models.BooleanField(default=False)
    notes = models.TextField(blank=True)
    cleared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cleared_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-initiated_at"]
