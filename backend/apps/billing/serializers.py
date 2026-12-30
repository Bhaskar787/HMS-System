from decimal import Decimal

import nepali_datetime
from django.utils import timezone
from rest_framework import serializers

from apps.charges.models import PendingCharge

from .invoices import creditable
from .models import (
    BillingSettings, CashierShift, CreditApproval, CreditNote, CreditNoteLine, DepositEntry, Invoice, InvoiceLine, PackageItem, Payer,
    Receipt, ReceiptTender, Refund, ServiceItem, ServicePrice, ShiftAcceptance, TaxRate,
)

ZERO = Decimal("0")


def money(**extra):
    return serializers.DecimalField(max_digits=14, decimal_places=2, **{"min_value": ZERO, **extra})


def shown(**extra):
    return serializers.DecimalField(max_digits=14, decimal_places=2, read_only=True, **extra)


def quantity():
    return serializers.DecimalField(max_digits=12, decimal_places=2, min_value=Decimal("0.01"))


def person(user) -> str:
    profile = getattr(user, "staff_profile", None)
    return profile.full_name if profile else user.get_username() if user else ""


class ByField(serializers.CharField):
    """A staff member's name instead of their id."""

    def __init__(self, **kwargs):
        super().__init__(**{"read_only": True, **kwargs})

    def to_representation(self, value):
        return person(value)


class RecordSerializer(serializers.ModelSerializer):
    recorded_by_name = serializers.SerializerMethodField()

    def get_recorded_by_name(self, row) -> str:
        return person(row.created_by)


# ---------------------------------------------------------------- setup

class TaxSerializer(serializers.ModelSerializer):
    class Meta:
        model = TaxRate
        fields = ["id", "name", "rate", "is_inclusive", "is_active"]
        read_only_fields = ["is_active"]
        extra_kwargs = {"rate": {"min_value": Decimal("0.01"), "max_value": Decimal("100")}, "is_inclusive": {"required": True}}


class PayerSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payer
        fields = ["id", "code", "name", "kind", "tax_number", "is_active"]


class BillingSettingsSerializer(RecordSerializer):
    medicine_tax_id = serializers.UUIDField(allow_null=True)
    refund_limit = money()
    low_deposit_level = money(allow_null=True)
    discount_limit_percent = serializers.DecimalField(max_digits=5, decimal_places=2, min_value=ZERO, max_value=Decimal("100"))

    class Meta:
        model = BillingSettings
        fields = ["legal_name", "address", "tax_number", "medicine_tax_id", "discount_limit_percent", "refund_limit", "low_deposit_level",
                  "created_at", "recorded_by_name"]


class BillingSetupSerializer(serializers.Serializer):
    settings = BillingSettingsSerializer(allow_null=True)
    taxes = TaxSerializer(many=True)
    payers = PayerSerializer(many=True)


class PackageItemSerializer(serializers.ModelSerializer):
    service_id = serializers.UUIDField()
    name = serializers.CharField(source="service.name", read_only=True)
    quantity = quantity()

    class Meta:
        model = PackageItem
        fields = ["service_id", "name", "quantity"]


class PackageInput(serializers.Serializer):
    items = PackageItemSerializer(many=True, max_length=100)


class ServiceSerializer(serializers.ModelSerializer):
    tax_id = serializers.UUIDField(allow_null=True, help_text="null: not taxed")
    tax_name = serializers.CharField(source="tax.name", read_only=True, default="")
    price = shown(allow_null=True, help_text="Today's general price")
    package_items = PackageItemSerializer(many=True, read_only=True)

    class Meta:
        model = ServiceItem
        fields = ["id", "code", "name", "head", "tax_id", "tax_name", "is_active", "price", "package_items"]


class ServiceInput(serializers.Serializer):
    code = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9 ._/-]*$", max_length=40)
    name = serializers.CharField(max_length=200)
    head = serializers.ChoiceField(choices=ServiceItem.Head.choices)
    tax_id = serializers.UUIDField(allow_null=True, help_text="Required: null says that this service is not taxed")
    is_active = serializers.BooleanField(required=False)
    price = money(required=False, allow_null=True)
    effective_from = serializers.DateField(required=False)


class PriceSerializer(RecordSerializer):
    amount = money(allow_null=True)
    payer_id = serializers.UUIDField(allow_null=True, required=False)
    payer_name = serializers.CharField(source="payer.name", read_only=True, default="")

    class Meta:
        model = ServicePrice
        fields = ["id", "amount", "payer_id", "payer_name", "effective_from", "created_at", "recorded_by_name"]


class UnpricedSerializer(serializers.Serializer):
    code = serializers.CharField()
    description = serializers.CharField()
    source_module = serializers.CharField()
    waiting = serializers.IntegerField()
    has_price = serializers.BooleanField(help_text="The price came with the charge; only the tax decision is missing.")
    problem = serializers.CharField()


# ---------------------------------------------------------------- patient account

class AccountPatientSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    uhid = serializers.CharField()
    name = serializers.CharField()
    sex = serializers.CharField()
    dob = serializers.DateField(allow_null=True)
    status = serializers.CharField()


class AccountRowSerializer(serializers.Serializer):
    patient = AccountPatientSerializer()
    waiting = serializers.IntegerField()
    drafts = serializers.IntegerField()
    due = shown()
    deposit = shown()


class WaitingChargeSerializer(serializers.ModelSerializer):
    price = shown(allow_null=True)
    problem = serializers.CharField(read_only=True)
    draft_id = serializers.UUIDField(allow_null=True, read_only=True)

    class Meta:
        model = PendingCharge
        fields = ["id", "service_code", "description", "quantity", "price", "problem", "occurred_at", "source_module", "draft_id"]


class StaySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField(source="encounter.number")
    status = serializers.CharField()
    admitted_at = serializers.DateTimeField()
    closed_at = serializers.DateTimeField(allow_null=True)


class ChargeGroupSerializer(serializers.Serializer):
    admission = StaySerializer(allow_null=True)
    charges = WaitingChargeSerializer(many=True)
    total = shown()
    unpriced = serializers.IntegerField()


class InvoiceRowSerializer(serializers.ModelSerializer):
    patient_id = serializers.UUIDField()
    patient_name = serializers.CharField(source="patient.name")
    patient_uhid = serializers.CharField(source="patient.uhid")
    payer_name = serializers.CharField(source="payer.name", default="")
    admission_number = serializers.CharField(source="admission.encounter.number", default="")
    credited = shown()
    paid = shown()
    balance = shown()
    credit_approved = shown()

    class Meta:
        model = Invoice
        fields = ["id", "number", "kind", "status", "patient_id", "patient_name", "patient_uhid", "payer_name", "admission_id",
                  "admission_number", "gross", "discount", "tax", "total", "credited", "paid", "balance", "credit_approved", "created_at",
                  "finalised_at"]


class RefundSerializer(RecordSerializer):
    patient_id = serializers.UUIDField()
    patient_name = serializers.CharField(source="patient.name")
    patient_uhid = serializers.CharField(source="patient.uhid")
    invoice_id = serializers.UUIDField(allow_null=True)
    invoice_number = serializers.CharField(source="invoice.number", default="")
    decided_by_name = ByField(source="decided_by")
    requested_by_me = serializers.SerializerMethodField()

    class Meta:
        model = Refund
        fields = ["id", "patient_id", "patient_name", "patient_uhid", "invoice_id", "invoice_number", "amount", "reason", "status",
                  "needs_approval", "recorded_by_name", "requested_by_me", "decided_by_name", "decision_note", "receipt_id", "created_at"]

    def get_requested_by_me(self, row) -> bool:
        return row.created_by_id == self.context.get("user_id")


class LateCancelSerializer(serializers.ModelSerializer):
    invoice_id = serializers.UUIDField(source="invoice_line.invoice_id")
    invoice_number = serializers.CharField(source="billed_reference")

    class Meta:
        model = PendingCharge
        fields = ["id", "description", "quantity", "source_cancel_reason", "source_cancelled_at", "invoice_id", "invoice_number"]


class AccountSerializer(serializers.Serializer):
    patient = AccountPatientSerializer()
    is_set_up = serializers.BooleanField(help_text="False until the billing rules are saved: invoices cannot be finalised.")
    deposits_on = serializers.BooleanField()
    deposit = shown()
    deposit_available = shown()
    groups = ChargeGroupSerializer(many=True)
    cancelled_after_billing = LateCancelSerializer(many=True, help_text="Work cancelled after it was billed: a credit note is due.")
    invoices = InvoiceRowSerializer(many=True)
    refunds = RefundSerializer(many=True)


class DeskChargeInput(serializers.Serializer):
    service_id = serializers.UUIDField()
    quantity = quantity()


class BillingReasonInput(serializers.Serializer):
    reason = serializers.CharField(max_length=250)


class DraftInput(serializers.Serializer):
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    charge_ids = serializers.ListField(child=serializers.UUIDField(), required=False, allow_empty=False, max_length=1000)
    payer_id = serializers.UUIDField(required=False, allow_null=True)


# ---------------------------------------------------------------- one invoice

class InvoiceLineSerializer(serializers.ModelSerializer):
    creditable = serializers.SerializerMethodField()

    class Meta:
        model = InvoiceLine
        fields = ["id", "charge_id", "code", "description", "head", "quantity", "covered", "unit_price", "problem", "gross", "discount",
                  "tax_name", "tax_rate", "tax_inclusive", "net", "tax", "total", "creditable"]

    def get_creditable(self, line) -> str:
        return f"{creditable(line):.2f}"


class CreditNoteLineSerializer(serializers.ModelSerializer):
    description = serializers.CharField(source="invoice_line.description")

    class Meta:
        model = CreditNoteLine
        fields = ["id", "description", "quantity", "net", "tax", "total"]


class CreditNoteSerializer(RecordSerializer):
    lines = CreditNoteLineSerializer(many=True)

    class Meta:
        model = CreditNote
        fields = ["id", "number", "reason", "bill_again", "net", "tax", "total", "lines", "created_at", "recorded_by_name"]


class CreditApprovalSerializer(RecordSerializer):
    payer_name = serializers.CharField(source="payer.name", default="")

    class Meta:
        model = CreditApproval
        fields = ["id", "amount", "payer_name", "due_date", "reason", "created_at", "recorded_by_name"]


class TenderSerializer(serializers.ModelSerializer):
    amount = money(min_value=Decimal("0.01"))

    class Meta:
        model = ReceiptTender
        fields = ["method", "amount", "reference"]


class ReceiptSerializer(RecordSerializer):
    patient_name = serializers.CharField(source="patient.name")
    patient_uhid = serializers.CharField(source="patient.uhid")
    invoice_number = serializers.CharField(source="invoice.number", default="")
    payer_name = serializers.CharField(source="payer.name", default="")
    tenders = TenderSerializer(many=True)

    class Meta:
        model = Receipt
        fields = ["id", "number", "kind", "patient_id", "patient_name", "patient_uhid", "invoice_id", "invoice_number", "payer_name",
                  "amount", "to_invoice", "to_deposit", "cash", "note", "tenders", "created_at", "recorded_by_name"]


class DepositEntrySerializer(RecordSerializer):
    receipt_number = serializers.CharField(source="receipt.number", default="")
    invoice_number = serializers.CharField(source="invoice.number", default="")

    class Meta:
        model = DepositEntry
        fields = ["id", "kind", "amount", "receipt_id", "receipt_number", "invoice_id", "invoice_number", "created_at", "recorded_by_name"]


class SellerSerializer(serializers.ModelSerializer):
    class Meta:
        model = BillingSettings
        fields = ["legal_name", "address", "tax_number"]


class InvoiceSerializer(InvoiceRowSerializer):
    lines = InvoiceLineSerializer(many=True)
    seller = SellerSerializer(source="settings", allow_null=True)
    issued_name = serializers.CharField(source="patient_name", help_text="The patient's name as printed when issued.")
    issued_date_bs = serializers.SerializerMethodField(help_text="Bikram Sambat date of issue")
    issued_by_name = ByField(source="finalised_by")
    discount_by_name = ByField(source="discount_by")
    discount_approved_by_name = ByField(source="discount_approved_by")
    discount_by_me = serializers.SerializerMethodField()
    discount_needs_approval = serializers.BooleanField()
    refundable = shown()
    deposit_available = shown()
    credit_notes = CreditNoteSerializer(many=True)
    receipts = ReceiptSerializer(many=True)
    deposit_entries = DepositEntrySerializer(many=True)
    credit_approvals = CreditApprovalSerializer(many=True)
    refunds = RefundSerializer(many=True)

    class Meta(InvoiceRowSerializer.Meta):
        fields = [*InvoiceRowSerializer.Meta.fields, "version", "payer_id", "taxable", "fiscal_year", "buyer_name", "buyer_tax_number", "lines",
                  "seller", "issued_name", "issued_date_bs", "issued_by_name", "discount_kind", "discount_value", "discount_reason",
                  "discount_by_name", "discount_by_me", "discount_approved_by_name", "discount_needs_approval", "refundable",
                  "deposit_available", "credit_notes", "receipts", "deposit_entries", "credit_approvals", "refunds"]

    def get_issued_date_bs(self, row) -> str:
        if row.finalised_at is None:
            return ""
        return nepali_datetime.date.from_datetime_date(timezone.localdate(row.finalised_at)).strftime("%Y-%m-%d")

    def get_discount_by_me(self, row) -> bool:
        return row.discount_by_id is not None and row.discount_by_id == self.context.get("user_id")


class DraftChangeInput(serializers.Serializer):
    """Send only the version to price the same charges again."""

    version = serializers.IntegerField()
    charge_ids = serializers.ListField(child=serializers.UUIDField(), required=False, allow_empty=False, max_length=1000)
    payer_id = serializers.UUIDField(required=False, allow_null=True)
    buyer_name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    buyer_tax_number = serializers.CharField(max_length=20, required=False, allow_blank=True)


class VersionInput(serializers.Serializer):
    version = serializers.IntegerField()


class DiscountInput(VersionInput):
    kind = serializers.ChoiceField(choices=[("", "Remove"), *Invoice.DiscountKind.choices], allow_blank=True)
    value = money(default=ZERO)
    reason = serializers.CharField(max_length=250, allow_blank=True, default="")


class DiscountDecisionInput(VersionInput):
    approve = serializers.BooleanField()


class CreditQuantityInput(serializers.Serializer):
    line_id = serializers.UUIDField()
    quantity = quantity()


class CreditNoteInput(BillingReasonInput):
    credited = money(help_text="The invoice's credited amount as shown, so that a repeated request is refused.")
    lines = CreditQuantityInput(many=True, required=False, allow_empty=False, help_text="Leave out to credit everything left.")
    bill_again = serializers.BooleanField(default=False)


class CreditApprovalInput(BillingReasonInput):
    amount = money()
    payer_id = serializers.UUIDField(required=False, allow_null=True)
    due_date = serializers.DateField(required=False, allow_null=True)


class RefundDecisionInput(serializers.Serializer):
    approve = serializers.BooleanField()
    note = serializers.CharField(max_length=250, allow_blank=True, default="")


class ApprovalsSerializer(serializers.Serializer):
    discounts = InvoiceRowSerializer(many=True)
    refunds = RefundSerializer(many=True)


class FolioSerializer(serializers.Serializer):
    admission = StaySerializer()
    patient = AccountPatientSerializer(source="admission.patient")
    billed = shown()
    unbilled = shown(help_text="Waiting charges and bed time so far, at today's rules")
    unpriced = serializers.IntegerField(help_text="Items left out of the amounts because no price is set")
    due = shown()
    deposit = shown()
    left = shown(help_text="Deposit minus everything due and unbilled")
    is_low = serializers.BooleanField()


# ---------------------------------------------------------------- cashier

class MethodTotalSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=ReceiptTender.Method.choices)
    received = shown()
    returned = shown()
    net = shown()


class AcceptanceSerializer(RecordSerializer):
    class Meta:
        model = ShiftAcceptance
        fields = ["counted_cash", "note", "created_at", "recorded_by_name"]


class ShiftSerializer(serializers.ModelSerializer):
    cashier_name = ByField(source="cashier")
    closed_by_name = ByField(source="closed_by")
    handed_to_name = ByField(source="handed_to")
    is_mine = serializers.SerializerMethodField()
    handed_to_me = serializers.SerializerMethodField()
    acceptance = AcceptanceSerializer(allow_null=True, default=None)

    class Meta:
        model = CashierShift
        fields = ["id", "number", "cashier_name", "counter", "status", "opened_at", "opening_cash", "closed_at", "closed_by_name",
                  "expected_cash", "counted_cash", "variance", "variance_reason", "handed_to_name", "is_mine", "handed_to_me", "acceptance"]

    def get_is_mine(self, row) -> bool:
        return row.cashier_id == self.context.get("user_id")

    def get_handed_to_me(self, row) -> bool:
        return row.handed_to_id is not None and row.handed_to_id == self.context.get("user_id")


class ShiftDetailSerializer(ShiftSerializer):
    cash_in = shown()
    cash_out = shown()
    drawer_cash = shown(help_text="Opening cash plus cash in minus cash out")
    methods = MethodTotalSerializer(many=True)
    receipts = ReceiptSerializer(many=True)

    class Meta(ShiftSerializer.Meta):
        fields = [*ShiftSerializer.Meta.fields, "cash_in", "cash_out", "drawer_cash", "methods", "receipts"]


class CashPersonSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()


class MyShiftSerializer(serializers.Serializer):
    shift = ShiftDetailSerializer(allow_null=True)
    people = CashPersonSerializer(many=True, help_text="Who the cash can be handed to")


class OpenShiftInput(serializers.Serializer):
    counter = serializers.CharField(max_length=60)
    opening_cash = money()


class CloseShiftInput(serializers.Serializer):
    counted_cash = money()
    variance_reason = serializers.CharField(max_length=300, allow_blank=True, default="")
    handed_to_id = serializers.IntegerField(required=False, allow_null=True)


class AcceptInput(serializers.Serializer):
    counted_cash = money()
    note = serializers.CharField(max_length=300, allow_blank=True, default="")


class TendersInput(serializers.Serializer):
    tenders = TenderSerializer(many=True, allow_empty=False, max_length=6)


class PaymentInput(TendersInput):
    keep_excess = serializers.BooleanField(default=False, help_text="Record anything above the balance as the patient's deposit")
    payer_id = serializers.UUIDField(required=False, allow_null=True)
    note = serializers.CharField(max_length=250, allow_blank=True, default="")


class DepositInput(TendersInput):
    note = serializers.CharField(max_length=250, allow_blank=True, default="")


class AmountInput(serializers.Serializer):
    amount = money(min_value=Decimal("0.01"))


class RefundInput(AmountInput, BillingReasonInput):
    pass


class GatewaySerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    is_enabled = serializers.BooleanField()


class DepositAccountSerializer(serializers.Serializer):
    patient = AccountPatientSerializer()
    balance = shown()
    available = shown()
    entries = DepositEntrySerializer(many=True)
    refunds = RefundSerializer(many=True)
