from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import (
    AttendanceLog,
    ClinicalPrivilege,
    CredentialRecord,
    DutyRoster,
    PayRun,
    Payslip,
    PayStructure,
    PayrollConfig,
    ShiftTemplate,
    StaffClearance,
)


class HrStaffSummarySerializer(serializers.Serializer):
    id = serializers.IntegerField()
    staff_code = serializers.CharField()
    full_name = serializers.CharField()
    designation = serializers.CharField()
    department_id = serializers.IntegerField(allow_null=True)
    status = serializers.CharField()


class CredentialRecordSerializer(serializers.ModelSerializer):
    staff_code = serializers.CharField(source="staff.staff_code", read_only=True)
    staff_name = serializers.CharField(source="staff.full_name", read_only=True)
    verified_by_username = serializers.SerializerMethodField()

    class Meta:
        model = CredentialRecord
        fields = (
            "id",
            "staff_id",
            "staff_code",
            "staff_name",
            "council",
            "council_name",
            "registration_number",
            "issued_date",
            "expiry_date",
            "verification_status",
            "verified_by_username",
            "verified_at",
            "notes",
        )

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_verified_by_username(self, obj) -> str | None:
        return obj.verified_by.username if obj.verified_by_id else None


class CredentialInputSerializer(serializers.Serializer):
    staff_id = serializers.IntegerField()
    council = serializers.ChoiceField(choices=CredentialRecord.Council.choices)
    council_name = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    registration_number = serializers.CharField(max_length=60)
    issued_date = serializers.DateField()
    expiry_date = serializers.DateField(required=False, allow_null=True, default=None)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class VerifyCredentialInputSerializer(serializers.Serializer):
    verification_status = serializers.ChoiceField(choices=CredentialRecord.VerificationStatus.choices)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class CredentialAlertItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    staff_id = serializers.IntegerField()
    staff_code = serializers.CharField()
    full_name = serializers.CharField()
    council = serializers.CharField()
    registration_number = serializers.CharField()
    expiry_date = serializers.CharField()
    verification_status = serializers.CharField()


class CredentialExpiryAlertsSerializer(serializers.Serializer):
    expired = CredentialAlertItemSerializer(many=True)
    days_30 = CredentialAlertItemSerializer(many=True)
    days_60 = CredentialAlertItemSerializer(many=True)
    days_90 = CredentialAlertItemSerializer(many=True)


class ClinicalPrivilegeSerializer(serializers.ModelSerializer):
    staff_code = serializers.CharField(source="staff.staff_code", read_only=True)
    staff_name = serializers.CharField(source="staff.full_name", read_only=True)
    granted_by_username = serializers.CharField(source="granted_by.username", read_only=True)

    class Meta:
        model = ClinicalPrivilege
        fields = (
            "id",
            "staff_id",
            "staff_code",
            "staff_name",
            "privilege_code",
            "scope",
            "granted_by_username",
            "valid_from",
            "valid_to",
            "status",
            "revoked_at",
            "revoke_reason",
        )


class GrantPrivilegeInputSerializer(serializers.Serializer):
    staff_id = serializers.IntegerField()
    privilege_code = serializers.CharField(max_length=40)
    scope = serializers.CharField(max_length=160)
    valid_from = serializers.DateField()
    valid_to = serializers.DateField(required=False, allow_null=True, default=None)


class RevokePrivilegeInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class ShiftTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ShiftTemplate
        fields = ("id", "code", "name", "start_time", "end_time", "is_active")


class ShiftTemplateInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=24)
    name = serializers.CharField(max_length=100)
    start_time = serializers.TimeField()
    end_time = serializers.TimeField()
    is_active = serializers.BooleanField(required=False, default=True)


class DutyRosterSerializer(serializers.ModelSerializer):
    staff_code = serializers.CharField(source="staff.staff_code", read_only=True)
    staff_name = serializers.CharField(source="staff.full_name", read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    shift_code = serializers.CharField(source="shift.code", read_only=True)
    shift_name = serializers.CharField(source="shift.name", read_only=True)
    start_time = serializers.TimeField(source="shift.start_time", read_only=True)
    end_time = serializers.TimeField(source="shift.end_time", read_only=True)

    class Meta:
        model = DutyRoster
        fields = (
            "id",
            "staff_id",
            "staff_code",
            "staff_name",
            "department_id",
            "department_code",
            "department_name",
            "shift_id",
            "shift_code",
            "shift_name",
            "start_time",
            "end_time",
            "roster_date",
            "on_call",
            "status",
            "notes",
        )


class DutyRosterInputSerializer(serializers.Serializer):
    staff_id = serializers.IntegerField()
    department_id = serializers.IntegerField()
    shift_id = serializers.UUIDField()
    roster_date = serializers.DateField()
    on_call = serializers.BooleanField(required=False, default=False)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class AttendanceLogSerializer(serializers.ModelSerializer):
    staff_code = serializers.CharField(source="staff.staff_code", read_only=True)
    staff_name = serializers.CharField(source="staff.full_name", read_only=True)

    class Meta:
        model = AttendanceLog
        fields = (
            "id",
            "staff_id",
            "staff_code",
            "staff_name",
            "biometric_id",
            "punch_at",
            "direction",
            "source_device",
            "idempotency_key",
        )


class AttendanceIngestInputSerializer(serializers.Serializer):
    staff_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    staff_code = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    biometric_id = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    punch_at = serializers.DateTimeField()
    direction = serializers.ChoiceField(choices=AttendanceLog.Direction.choices)
    source_device = serializers.CharField(max_length=80)
    idempotency_key = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")


class TaxBracketSerializer(serializers.Serializer):
    up_to = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    rate_percent = serializers.DecimalField(max_digits=6, decimal_places=3)


class AllowanceComponentSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=100)


class PayrollConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = PayrollConfig
        fields = (
            "currency",
            "ssf_base",
            "ssf_employee_percent",
            "ssf_employer_percent",
            "tax_brackets",
            "allowance_components",
        )


class PayrollConfigInputSerializer(serializers.Serializer):
    currency = serializers.CharField(max_length=10, required=False, default="NPR")
    ssf_base = serializers.ChoiceField(choices=PayrollConfig.SsfBase.choices, default=PayrollConfig.SsfBase.BASIC)
    ssf_employee_percent = serializers.DecimalField(max_digits=6, decimal_places=3, default="0.000")
    ssf_employer_percent = serializers.DecimalField(max_digits=6, decimal_places=3, default="0.000")
    tax_brackets = TaxBracketSerializer(many=True, required=False, default=list)
    allowance_components = AllowanceComponentSerializer(many=True, required=False, default=list)


class PayStructureSerializer(serializers.ModelSerializer):
    staff_code = serializers.CharField(source="staff.staff_code", read_only=True)
    staff_name = serializers.CharField(source="staff.full_name", read_only=True)

    class Meta:
        model = PayStructure
        fields = (
            "id",
            "staff_id",
            "staff_code",
            "staff_name",
            "effective_from",
            "basic_salary",
            "allowances",
            "deductions",
            "is_active",
        )


class PayStructureInputSerializer(serializers.Serializer):
    staff_id = serializers.IntegerField()
    effective_from = serializers.DateField()
    basic_salary = serializers.DecimalField(max_digits=14, decimal_places=2)
    allowances = serializers.JSONField(required=False, default=dict)
    deductions = serializers.JSONField(required=False, default=dict)
    is_active = serializers.BooleanField(required=False, default=True)


class PayslipSerializer(serializers.ModelSerializer):
    staff_code = serializers.CharField(source="staff.staff_code", read_only=True)
    staff_name = serializers.CharField(source="staff.full_name", read_only=True)

    class Meta:
        model = Payslip
        fields = (
            "id",
            "staff_id",
            "staff_code",
            "staff_name",
            "basic_salary",
            "allowances_breakdown",
            "allowances_total",
            "gross_pay",
            "ssf_employee",
            "ssf_employer",
            "income_tax",
            "other_deductions",
            "total_deductions",
            "net_pay",
        )


class PayRunSerializer(serializers.ModelSerializer):
    payslips = PayslipSerializer(many=True, read_only=True)

    class Meta:
        model = PayRun
        fields = (
            "id",
            "run_number",
            "period_year",
            "period_month",
            "status",
            "total_gross",
            "total_deductions",
            "total_net",
            "calculated_at",
            "approved_at",
            "finalised_at",
            "payslips",
        )


class PayRunInputSerializer(serializers.Serializer):
    period_year = serializers.IntegerField(min_value=2000, max_value=2100)
    period_month = serializers.IntegerField(min_value=1, max_value=12)


class StaffClearanceSerializer(serializers.ModelSerializer):
    staff_code = serializers.CharField(source="staff.staff_code", read_only=True)
    staff_name = serializers.CharField(source="staff.full_name", read_only=True)
    active_privilege_count = serializers.SerializerMethodField()

    class Meta:
        model = StaffClearance
        fields = (
            "id",
            "staff_id",
            "staff_code",
            "staff_name",
            "status",
            "privileges_revoked",
            "handover_completed",
            "assets_returned",
            "accounts_settled",
            "notes",
            "active_privilege_count",
            "initiated_at",
            "cleared_at",
        )

    @extend_schema_field(serializers.IntegerField())
    def get_active_privilege_count(self, obj) -> int:
        return ClinicalPrivilege.objects.filter(
            facility_id=obj.facility_id, staff_id=obj.staff_id, status=ClinicalPrivilege.Status.ACTIVE
        ).count()


class InitiateClearanceInputSerializer(serializers.Serializer):
    staff_id = serializers.IntegerField()
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class UpdateClearanceInputSerializer(serializers.Serializer):
    privileges_revoked = serializers.BooleanField(required=False)
    handover_completed = serializers.BooleanField(required=False)
    assets_returned = serializers.BooleanField(required=False)
    accounts_settled = serializers.BooleanField(required=False)
    notes = serializers.CharField(required=False, allow_blank=True)
