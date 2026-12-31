import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.models import AuditedModel
from apps.stores.models import TenantOwnedMixin


def filled(name: str) -> Q:
    return ~Q(**{name: ""})


def money(**extra):
    return models.DecimalField(max_digits=14, decimal_places=2, **extra)


class FinanceRecord(TenantOwnedMixin, AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class Account(FinanceRecord):
    class AccountType(models.TextChoices):
        ASSET = "asset", "Asset"
        LIABILITY = "liability", "Liability"
        EQUITY = "equity", "Equity"
        REVENUE = "revenue", "Revenue"
        EXPENSE = "expense", "Expense"

    code = models.CharField(max_length=20)
    name = models.CharField(max_length=160)
    account_type = models.CharField(max_length=12, choices=AccountType.choices)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="children")
    is_system = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="finance_account_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="finance_account_named"),
        ]


class FiscalPeriod(FinanceRecord):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    name = models.CharField(max_length=60)
    fiscal_year = models.CharField(max_length=7)
    start_date = models.DateField()
    end_date = models.DateField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-start_date"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "name"], name="finance_period_name_unique"),
            models.CheckConstraint(condition=Q(end_date__gte=F("start_date")), name="finance_period_dates_valid"),
            models.CheckConstraint(condition=filled("name") & filled("fiscal_year"), name="finance_period_named"),
        ]


class PostingRule(FinanceRecord):
    class SourceType(models.TextChoices):
        BILLING_INVOICE = "billing_invoice", "Billing finalised invoice"
        BILLING_CREDIT_NOTE = "billing_credit_note", "Billing credit note"
        BILLING_RECEIPT = "billing_receipt", "Billing receipt"
        BILLING_REFUND = "billing_refund", "Billing refund"
        CLAIMS_REMITTANCE = "claims_remittance", "Claims remittance"
        STORES_GRN = "stores_grn", "Stores GRN"

    source_type = models.CharField(max_length=24, choices=SourceType.choices)
    match_key = models.CharField(max_length=40, default="*")
    debit_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    credit_account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="+")
    description_template = models.CharField(max_length=200, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["source_type", "match_key"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "source_type", "match_key"], name="finance_posting_rule_unique"
            ),
            models.CheckConstraint(condition=filled("match_key"), name="finance_posting_rule_key"),
            models.CheckConstraint(
                condition=~Q(debit_account=F("credit_account")), name="finance_posting_rule_distinct_accounts"
            ),
        ]


class JournalEntry(FinanceRecord):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        POSTED = "posted", "Posted"
        REVERSED = "reversed", "Reversed"

    number = models.CharField(max_length=40, blank=True, editable=False)
    fiscal_year = models.CharField(max_length=7, blank=True, editable=False)
    period = models.ForeignKey(FiscalPeriod, on_delete=models.PROTECT, related_name="journal_entries")
    entry_date = models.DateField()
    description = models.CharField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)

    source_module = models.CharField(max_length=32, blank=True)
    source_type = models.CharField(max_length=40, blank=True)
    source_id = models.CharField(max_length=80, blank=True)
    reversal_of = models.OneToOneField(
        "self", null=True, blank=True, on_delete=models.PROTECT, related_name="reversed_by_entry"
    )

    total_debit = money(default=Decimal("0.00"))
    total_credit = money(default=Decimal("0.00"))
    posted_at = models.DateTimeField(null=True, blank=True)
    posted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-entry_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "number"], condition=filled("number"), name="finance_journal_number_unique"
            ),
            models.UniqueConstraint(
                fields=["facility", "source_module", "source_type", "source_id"],
                condition=filled("source_id"),
                name="finance_journal_source_idempotent",
            ),
            models.CheckConstraint(
                condition=Q(status="draft", number="", posted_at__isnull=True)
                | (
                    Q(
                        status__in=["posted", "reversed"],
                        posted_at__isnull=False,
                        total_debit=F("total_credit"),
                        total_debit__gt=0,
                    )
                    & filled("number")
                ),
                name="finance_journal_posted_balanced",
            ),
            models.CheckConstraint(condition=filled("description"), name="finance_journal_described"),
        ]
        indexes = [
            models.Index(fields=["facility", "status", "entry_date"], name="finance_journal_date_idx"),
        ]


class JournalLine(FinanceRecord):
    entry = models.ForeignKey(JournalEntry, on_delete=models.CASCADE, related_name="lines")
    position = models.PositiveSmallIntegerField()
    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="journal_lines")
    description = models.CharField(max_length=200, blank=True)
    debit = money(default=Decimal("0.00"))
    credit = money(default=Decimal("0.00"))

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["entry", "position"], name="finance_journal_line_pos_unique"),
            models.CheckConstraint(
                condition=(Q(debit__gt=0, credit=0) | Q(credit__gt=0, debit=0)),
                name="finance_journal_line_one_sided",
            ),
        ]


class BankStatementLine(FinanceRecord):
    class Status(models.TextChoices):
        UNMATCHED = "unmatched", "Unmatched"
        MATCHED = "matched", "Matched"
        IGNORED = "ignored", "Ignored"

    account = models.ForeignKey(Account, on_delete=models.PROTECT, related_name="bank_lines")
    statement_date = models.DateField()
    reference = models.CharField(max_length=100)
    description = models.CharField(max_length=250, blank=True)
    amount = money(help_text="Positive for bank deposit/credit; negative for withdrawal/debit.")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.UNMATCHED)
    matched_receipt = models.ForeignKey(
        "billing.Receipt", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    matched_remittance = models.ForeignKey(
        "claims.RemittanceAdvice", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    matched_journal = models.ForeignKey(
        JournalEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    matched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    matched_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-statement_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=filled("reference") & ~Q(amount=0), name="finance_bank_line_valid"),
            models.CheckConstraint(
                condition=~Q(status="matched")
                | Q(matched_receipt__isnull=False)
                | Q(matched_remittance__isnull=False)
                | Q(matched_journal__isnull=False),
                name="finance_bank_matched_has_target",
            ),
        ]


class DoctorShareRule(FinanceRecord):
    class ShareType(models.TextChoices):
        PERCENT = "percent", "Percent of net billed"
        FLAT = "flat", "Flat amount per line"

    practitioner = models.ForeignKey(
        "identity.PractitionerProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="share_rules"
    )
    department = models.ForeignKey(
        "core.Department", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    service_head = models.CharField(max_length=20, blank=True, help_text="Blank applies to all service heads.")
    share_type = models.CharField(max_length=10, choices=ShareType.choices, default=ShareType.PERCENT)
    share_value = money()
    tds_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    effective_from = models.DateField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(share_value__gte=0), name="finance_share_value_nonneg"),
            models.CheckConstraint(
                condition=Q(tds_percent__gte=0, tds_percent__lte=100), name="finance_share_tds_range"
            ),
            models.CheckConstraint(
                condition=~Q(share_type="percent") | Q(share_value__lte=100), name="finance_share_pct_range"
            ),
        ]


class DoctorPayoutStatement(FinanceRecord):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        APPROVED = "approved", "Approved"
        POSTED = "posted", "Posted to GL"

    number = models.CharField(max_length=40, editable=False)
    fiscal_year = models.CharField(max_length=7, editable=False)
    practitioner = models.ForeignKey(
        "identity.PractitionerProfile", on_delete=models.PROTECT, related_name="payout_statements"
    )
    period_start = models.DateField()
    period_end = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    gross_billed = money(default=Decimal("0.00"))
    doctor_share = money(default=Decimal("0.00"))
    tds_amount = money(default=Decimal("0.00"))
    net_payable = money(default=Decimal("0.00"))
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    journal_entry = models.ForeignKey(
        JournalEntry, null=True, blank=True, on_delete=models.PROTECT, related_name="doctor_payouts"
    )

    class Meta:
        ordering = ["-period_end", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="finance_payout_number_unique"),
            models.CheckConstraint(condition=Q(period_end__gte=F("period_start")), name="finance_payout_period_valid"),
            models.CheckConstraint(
                condition=Q(net_payable=F("doctor_share") - F("tds_amount")),
                name="finance_payout_adds_up",
            ),
            models.CheckConstraint(
                condition=Q(approved_by__isnull=True) | ~Q(approved_by=F("created_by")),
                name="finance_payout_two_people",
            ),
        ]


class DoctorPayoutLine(FinanceRecord):
    statement = models.ForeignKey(DoctorPayoutStatement, on_delete=models.CASCADE, related_name="lines")
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.PROTECT, related_name="+")
    invoice_line = models.OneToOneField(
        "billing.InvoiceLine", on_delete=models.PROTECT, related_name="doctor_payout_line"
    )
    rule = models.ForeignKey(DoctorShareRule, on_delete=models.PROTECT, related_name="+")
    base_amount = money()
    share_amount = money()
    tds_amount = money()
    net_payable = money()

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(net_payable=F("share_amount") - F("tds_amount")),
                name="finance_payout_line_adds_up",
            ),
        ]
