from rest_framework import serializers

from apps.billing.models import Receipt
from apps.claims.models import RemittanceAdvice
from apps.core.models import Department
from apps.identity.models import PractitionerProfile

from .models import (
    Account,
    BankStatementLine,
    DoctorPayoutLine,
    DoctorPayoutStatement,
    DoctorShareRule,
    FiscalPeriod,
    JournalEntry,
    JournalLine,
    PostingRule,
)


class LedgerAccountSerializer(serializers.ModelSerializer):
    parent_code = serializers.CharField(source="parent.code", read_only=True, default="")

    class Meta:
        model = Account
        fields = ("id", "code", "name", "account_type", "parent", "parent_code", "is_system", "is_active")
        read_only_fields = ("id", "parent_code", "is_system")


class AccountInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=160)
    account_type = serializers.ChoiceField(choices=Account.AccountType.choices)
    parent_id = serializers.UUIDField(required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False, default=True)


class FiscalPeriodSerializer(serializers.ModelSerializer):
    class Meta:
        model = FiscalPeriod
        fields = ("id", "name", "fiscal_year", "start_date", "end_date", "status", "closed_at")


class FiscalPeriodCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=60)
    fiscal_year = serializers.CharField(max_length=7)
    start_date = serializers.DateField()
    end_date = serializers.DateField()


class PostingRuleSerializer(serializers.ModelSerializer):
    debit_code = serializers.CharField(source="debit_account.code", read_only=True)
    debit_name = serializers.CharField(source="debit_account.name", read_only=True)
    credit_code = serializers.CharField(source="credit_account.code", read_only=True)
    credit_name = serializers.CharField(source="credit_account.name", read_only=True)

    class Meta:
        model = PostingRule
        fields = (
            "id",
            "source_type",
            "match_key",
            "debit_account_id",
            "debit_code",
            "debit_name",
            "credit_account_id",
            "credit_code",
            "credit_name",
            "description_template",
            "is_active",
        )


class PostingRuleInputSerializer(serializers.Serializer):
    source_type = serializers.ChoiceField(choices=PostingRule.SourceType.choices)
    match_key = serializers.CharField(max_length=40, default="*")
    debit_account_id = serializers.UUIDField()
    credit_account_id = serializers.UUIDField()
    description_template = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    is_active = serializers.BooleanField(required=False, default=True)


class JournalLineSerializer(serializers.ModelSerializer):
    account_code = serializers.CharField(source="account.code", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)

    class Meta:
        model = JournalLine
        fields = ("id", "position", "account_id", "account_code", "account_name", "description", "debit", "credit")


class JournalEntrySerializer(serializers.ModelSerializer):
    period_name = serializers.CharField(source="period.name", read_only=True)
    lines = JournalLineSerializer(many=True, read_only=True)

    class Meta:
        model = JournalEntry
        fields = (
            "id",
            "number",
            "fiscal_year",
            "period_id",
            "period_name",
            "entry_date",
            "description",
            "status",
            "source_module",
            "source_type",
            "source_id",
            "reversal_of_id",
            "total_debit",
            "total_credit",
            "posted_at",
            "created_at",
            "lines",
        )


class JournalLineInputSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    description = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    debit = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, default=0)
    credit = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, default=0)


class JournalEntryCreateSerializer(serializers.Serializer):
    entry_date = serializers.DateField()
    description = serializers.CharField(max_length=300)
    post_now = serializers.BooleanField(required=False, default=False)
    lines = JournalLineInputSerializer(many=True, allow_empty=False)


class JournalReverseSerializer(serializers.Serializer):
    reversal_date = serializers.DateField(required=False, allow_null=True)
    reason = serializers.CharField(max_length=250)


class LedgerSyncInputSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()


class LedgerSyncResultSerializer(serializers.Serializer):
    posted_count = serializers.IntegerField()
    posted_numbers = serializers.ListField(child=serializers.CharField())
    skipped_existing = serializers.IntegerField()
    unmapped = serializers.ListField(child=serializers.DictField())
    skipped_periods = serializers.ListField(child=serializers.DictField())


class BankStatementLineSerializer(serializers.ModelSerializer):
    account_code = serializers.CharField(source="account.code", read_only=True)
    account_name = serializers.CharField(source="account.name", read_only=True)
    matched_receipt_number = serializers.CharField(source="matched_receipt.number", read_only=True, default="")
    matched_remittance_number = serializers.CharField(source="matched_remittance.advice_number", read_only=True, default="")
    matched_journal_number = serializers.CharField(source="matched_journal.number", read_only=True, default="")

    class Meta:
        model = BankStatementLine
        fields = (
            "id",
            "account_id",
            "account_code",
            "account_name",
            "statement_date",
            "reference",
            "description",
            "amount",
            "status",
            "matched_receipt_id",
            "matched_receipt_number",
            "matched_remittance_id",
            "matched_remittance_number",
            "matched_journal_id",
            "matched_journal_number",
            "matched_at",
        )


class BankStatementLineCreateSerializer(serializers.Serializer):
    account_id = serializers.UUIDField()
    statement_date = serializers.DateField()
    reference = serializers.CharField(max_length=100)
    description = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)


class BankMatchInputSerializer(serializers.Serializer):
    receipt_id = serializers.UUIDField(required=False, allow_null=True)
    remittance_id = serializers.UUIDField(required=False, allow_null=True)
    journal_id = serializers.UUIDField(required=False, allow_null=True)
    ignore = serializers.BooleanField(required=False, default=False)


class DoctorShareRuleSerializer(serializers.ModelSerializer):
    practitioner_name = serializers.CharField(source="practitioner.staff.full_name", read_only=True, default="")
    department_name = serializers.CharField(source="department.name", read_only=True, default="")

    class Meta:
        model = DoctorShareRule
        fields = (
            "id",
            "practitioner_id",
            "practitioner_name",
            "department_id",
            "department_name",
            "service_head",
            "share_type",
            "share_value",
            "tds_percent",
            "effective_from",
            "is_active",
        )


class DoctorShareRuleInputSerializer(serializers.Serializer):
    practitioner_id = serializers.IntegerField(required=False, allow_null=True)
    department_id = serializers.IntegerField(required=False, allow_null=True)
    service_head = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    share_type = serializers.ChoiceField(choices=DoctorShareRule.ShareType.choices, default=DoctorShareRule.ShareType.PERCENT)
    share_value = serializers.DecimalField(max_digits=14, decimal_places=2)
    tds_percent = serializers.DecimalField(max_digits=5, decimal_places=2, required=False, default=0)
    effective_from = serializers.DateField()
    is_active = serializers.BooleanField(required=False, default=True)


class DoctorPayoutLineSerializer(serializers.ModelSerializer):
    invoice_number = serializers.CharField(source="invoice.number", read_only=True)
    description = serializers.CharField(source="invoice_line.description", read_only=True)
    service_head = serializers.CharField(source="invoice_line.head", read_only=True)

    class Meta:
        model = DoctorPayoutLine
        fields = (
            "id",
            "invoice_id",
            "invoice_number",
            "invoice_line_id",
            "description",
            "service_head",
            "base_amount",
            "share_amount",
            "tds_amount",
            "net_payable",
        )


class DoctorPayoutStatementSerializer(serializers.ModelSerializer):
    practitioner_name = serializers.CharField(source="practitioner.staff.full_name", read_only=True)
    journal_number = serializers.CharField(source="journal_entry.number", read_only=True, default="")
    lines = DoctorPayoutLineSerializer(many=True, read_only=True)
    created_by_me = serializers.SerializerMethodField()

    class Meta:
        model = DoctorPayoutStatement
        fields = (
            "id",
            "number",
            "fiscal_year",
            "practitioner_id",
            "practitioner_name",
            "period_start",
            "period_end",
            "status",
            "gross_billed",
            "doctor_share",
            "tds_amount",
            "net_payable",
            "approved_at",
            "journal_entry_id",
            "journal_number",
            "created_by_me",
            "created_at",
            "lines",
        )

    def get_created_by_me(self, obj) -> bool:
        uid = self.context.get("user_id")
        return bool(uid and obj.created_by_id == uid)


class DoctorPayoutGenerateSerializer(serializers.Serializer):
    practitioner_id = serializers.IntegerField()
    period_start = serializers.DateField()
    period_end = serializers.DateField()


class DoctorPayoutApproveSerializer(serializers.Serializer):
    post_to_gl = serializers.BooleanField(required=False, default=False)
    expense_account_id = serializers.UUIDField(required=False, allow_null=True)
    payable_account_id = serializers.UUIDField(required=False, allow_null=True)
    tds_account_id = serializers.UUIDField(required=False, allow_null=True)
    entry_date = serializers.DateField(required=False, allow_null=True)


class FinanceOptionsSerializer(serializers.Serializer):
    practitioners = serializers.ListField(child=serializers.DictField())
    departments = serializers.ListField(child=serializers.DictField())
    receipts = serializers.ListField(child=serializers.DictField())
    remittances = serializers.ListField(child=serializers.DictField())


class TrialBalanceSerializer(serializers.Serializer):
    as_of_date = serializers.DateField(allow_null=True)
    period_id = serializers.UUIDField(allow_null=True)
    total_debit = serializers.CharField()
    total_credit = serializers.CharField()
    is_balanced = serializers.BooleanField()
    accounts = serializers.ListField(child=serializers.DictField())


class ProfitAndLossSerializer(serializers.Serializer):
    date_from = serializers.DateField()
    date_to = serializers.DateField()
    revenues = serializers.ListField(child=serializers.DictField())
    expenses = serializers.ListField(child=serializers.DictField())
    total_revenue = serializers.CharField()
    total_expense = serializers.CharField()
    net_surplus = serializers.CharField()


class BalanceSheetSerializer(serializers.Serializer):
    as_of_date = serializers.DateField()
    assets = serializers.ListField(child=serializers.DictField())
    liabilities = serializers.ListField(child=serializers.DictField())
    equity = serializers.ListField(child=serializers.DictField())
    retained_earnings = serializers.CharField()
    total_assets = serializers.CharField()
    total_liabilities = serializers.CharField()
    total_equity = serializers.CharField()
    total_liabilities_and_equity = serializers.CharField()
    is_balanced = serializers.BooleanField()


class GlExportRowSerializer(serializers.Serializer):
    journal_number = serializers.CharField()
    entry_date = serializers.DateField()
    period = serializers.CharField()
    status = serializers.CharField()
    entry_description = serializers.CharField()
    source_module = serializers.CharField()
    source_type = serializers.CharField()
    source_id = serializers.CharField()
    account_code = serializers.CharField()
    account_name = serializers.CharField()
    line_description = serializers.CharField()
    debit = serializers.CharField()
    credit = serializers.CharField()
