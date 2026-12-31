"""Billing records: prices, invoices, money received and money held.

Other modules only write apps.charges.PendingCharge. An invoice is made from those charges;
once finalised it never changes (database triggers refuse it) and is corrected only by a
credit note. Nothing stores "paid" or "balance": selectors.with_balances adds up the ledgers.
"""
from django.db import models
from django.db.models import F, Q

from apps.emergency.models import AppendOnlyRecord, EmergencyRecord as FacilityRecord


def filled(name):
    return ~Q(**{name: ""})


def money(**extra):
    return models.DecimalField(max_digits=14, decimal_places=2, **extra)


# ---------------------------------------------------------------- hospital choices

class TaxRate(FacilityRecord):
    """A tax the hospital charges. The rate never changes: retire it and add a new one."""

    name = models.CharField(max_length=60, help_text="As printed on the invoice.")
    rate = models.DecimalField(max_digits=5, decimal_places=2, help_text="Percent")
    is_inclusive = models.BooleanField(help_text="Prices already contain this tax.")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(rate__gt=0, rate__lte=100), name="billing_tax_rate_range"),
            models.CheckConstraint(condition=filled("name"), name="billing_tax_named"),
        ]


class BillingSettings(AppendOnlyRecord):
    """The hospital's rules. Nothing is finalised until it has saved them once; a change adds
    a row and every invoice keeps the row it was made under."""

    legal_name = models.CharField(max_length=200)
    address = models.CharField(max_length=300)
    tax_number = models.CharField(max_length=20, help_text="PAN or VAT number printed on invoices.")
    medicine_tax = models.ForeignKey(
        TaxRate, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
        help_text="Tax on medicines sold at the price printed on the pack. Empty: not taxed.")
    discount_limit_percent = models.DecimalField(
        max_digits=5, decimal_places=2, help_text="A discount above this share of the bill needs a second person.")
    refund_limit = money(help_text="Refunds to one patient above this amount in a day need a second person.")
    low_deposit_level = money(
        null=True, blank=True, help_text="Alert when an inpatient's deposit left after costs falls below this. Empty: no alert.")

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=filled("legal_name") & filled("address") & filled("tax_number"), name="billing_seller_named"),
            models.CheckConstraint(
                condition=Q(discount_limit_percent__gte=0, discount_limit_percent__lte=100, refund_limit__gte=0),
                name="billing_limits_range"),
        ]


class Payer(FacilityRecord):
    """An organisation that pays for patients: insurer, government scheme, company."""

    class Kind(models.TextChoices):
        INSURANCE = "insurance", "Insurance"
        GOVERNMENT = "government", "Government scheme"
        CORPORATE = "corporate", "Company"
        OTHER = "other", "Other"

    code = models.CharField(max_length=20)
    name = models.CharField(max_length=160)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    tax_number = models.CharField(max_length=20, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="billing_payer_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="billing_payer_named"),
        ]


class ServiceItem(FacilityRecord):
    """One thing the hospital charges for. `code` is what clinical modules put on a charge."""

    class Head(models.TextChoices):
        REGISTRATION = "registration", "Registration"
        CONSULTATION = "consultation", "Consultation"
        LABORATORY = "laboratory", "Laboratory"
        IMAGING = "imaging", "Imaging"
        BED = "bed", "Bed"
        EMERGENCY = "emergency", "Emergency"
        PROCEDURE = "procedure", "Procedure and theatre"
        NURSING = "nursing", "Nursing"
        MEDICINE = "medicine", "Medicine and supplies"
        PACKAGE = "package", "Package"
        OTHER = "other", "Other"

    code = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    head = models.CharField(max_length=12, choices=Head.choices, help_text="Revenue head for reports and accounts.")
    tax = models.ForeignKey(TaxRate, null=True, blank=True, on_delete=models.PROTECT, related_name="+",
                            help_text="Empty: not taxed.")
    is_active = models.BooleanField(default=True, help_text="Can be added at the billing desk.")

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="billing_service_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="billing_service_named"),
        ]


class ServicePrice(AppendOnlyRecord):
    """A price from a date on, for everyone or for one payer. The newest row whose date has come
    counts; an empty amount ends the price. Finalised invoices keep the price they were made with."""

    service = models.ForeignKey(ServiceItem, on_delete=models.PROTECT, related_name="prices")
    payer = models.ForeignKey(Payer, null=True, blank=True, on_delete=models.PROTECT, related_name="tariff")
    amount = money(null=True, blank=True)
    effective_from = models.DateField()

    class Meta:
        ordering = ["-effective_from", "-created_at"]
        constraints = [models.CheckConstraint(
            condition=Q(amount__isnull=True) | Q(amount__gte=0), name="billing_price_nonnegative")]
        indexes = [models.Index(fields=["facility", "service", "-effective_from"], name="billing_price_lookup_idx")]


class PackageItem(FacilityRecord):
    """What a package's price already covers. More than this quantity is billed normally."""

    package = models.ForeignKey(ServiceItem, on_delete=models.PROTECT, related_name="package_items")
    service = models.ForeignKey(ServiceItem, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(max_digits=12, decimal_places=2)

    class Meta:
        ordering = ["service__name"]
        constraints = [
            models.UniqueConstraint(fields=["package", "service"], name="billing_package_service_once"),
            models.CheckConstraint(condition=Q(quantity__gt=0) & ~Q(package=F("service")), name="billing_package_item_valid"),
        ]


# ---------------------------------------------------------------- invoices

class Invoice(FacilityRecord):
    class Kind(models.TextChoices):
        OP = "op", "Outpatient"
        IP_INTERIM = "ip_interim", "Inpatient, interim"
        IP_FINAL = "ip_final", "Inpatient, final"

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        FINALISED = "finalised", "Finalised"

    class DiscountKind(models.TextChoices):
        PERCENT = "percent", "Percent"
        AMOUNT = "amount", "Amount"

    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="invoices")
    admission = models.ForeignKey("ipd.Admission", null=True, blank=True, on_delete=models.PROTECT, related_name="invoices")
    payer = models.ForeignKey(Payer, null=True, blank=True, on_delete=models.PROTECT, related_name="invoices",
                              help_text="Whose tariff applies. The patient still owes the bill until a credit is approved.")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.DRAFT)
    version = models.PositiveIntegerField(default=1)

    discount_kind = models.CharField(max_length=7, choices=DiscountKind.choices, blank=True)
    discount_value = money(default=0)
    discount_reason = models.CharField(max_length=250, blank=True)
    discount_by = models.ForeignKey("identity.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    discount_approved_by = models.ForeignKey(
        "identity.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    discount_approved_at = models.DateTimeField(null=True, blank=True)

    gross = money(default=0)
    discount = money(default=0)
    taxable = money(default=0, help_text="Taxed lines, after discount and before tax.")
    tax = money(default=0)
    total = money(default=0)

    # Filled when finalised, and printed from here for ever.
    number = models.CharField(max_length=30, blank=True, editable=False, help_text="INV/2083-84/00001")
    fiscal_year = models.CharField(max_length=7, blank=True, editable=False)
    finalised_at = models.DateTimeField(null=True, blank=True)
    finalised_by = models.ForeignKey("identity.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    settings = models.ForeignKey(BillingSettings, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    patient_name = models.CharField(max_length=200, blank=True)
    patient_uhid = models.CharField(max_length=20, blank=True)
    buyer_name = models.CharField(max_length=200, blank=True, help_text="When the bill is made out to someone else.")
    buyer_tax_number = models.CharField(max_length=20, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], condition=filled("number"), name="billing_invoice_number_unique"),
            models.UniqueConstraint(
                fields=["patient", "facility"], condition=Q(status="draft", admission__isnull=True), name="billing_one_op_draft"),
            models.UniqueConstraint(fields=["admission"], condition=Q(status="draft"), name="billing_one_draft_per_admission"),
            models.CheckConstraint(
                condition=Q(status="draft", number="", finalised_at__isnull=True)
                | (Q(status="finalised", finalised_at__isnull=False, settings__isnull=False) & filled("number")),
                name="billing_finalised_is_complete"),
            models.CheckConstraint(
                condition=Q(kind="op", admission__isnull=True) | (~Q(kind="op") & Q(admission__isnull=False)),
                name="billing_ip_invoice_has_admission"),
            models.CheckConstraint(
                condition=Q(discount_kind="", discount_value=0) | (~Q(discount_kind="") & filled("discount_reason")),
                name="billing_discount_has_reason"),
            models.CheckConstraint(
                condition=Q(discount_approved_by__isnull=True) | ~Q(discount_approved_by=F("discount_by")),
                name="billing_discount_two_people"),
            models.CheckConstraint(
                condition=Q(discount__gte=0, discount__lte=F("gross"), tax__gte=0, total__gte=0), name="billing_totals_valid"),
        ]
        indexes = [
            models.Index(fields=["facility", "status", "-finalised_at"], name="billing_invoice_list_idx"),
            models.Index(fields=["patient", "status"], name="billing_invoice_patient_idx"),
        ]


class InvoiceLine(FacilityRecord):
    """One charge on one invoice. A discarded draft deletes its lines; the charge waits again."""

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="lines")
    charge = models.OneToOneField("charges.PendingCharge", on_delete=models.PROTECT, related_name="invoice_line")
    position = models.PositiveSmallIntegerField()
    code = models.CharField(max_length=40)
    description = models.CharField(max_length=250)
    head = models.CharField(max_length=12, choices=ServiceItem.Head.choices)
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    covered = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text="Quantity inside a package.")
    unit_price = money(null=True, blank=True, help_text="Empty on a draft: the price is not set yet.")
    problem = models.CharField(max_length=200, blank=True, help_text="Why this line cannot be billed yet.")
    gross = money(default=0)
    discount = money(default=0)
    tax_name = models.CharField(max_length=60, blank=True)
    tax_rate = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    tax_inclusive = models.BooleanField(default=False)
    net = money(default=0, help_text="After discount, before tax.")
    tax = money(default=0)
    total = money(default=0)

    class Meta:
        ordering = ["position"]
        constraints = [
            models.UniqueConstraint(fields=["invoice", "position"], name="billing_line_position_unique"),
            models.CheckConstraint(condition=Q(total=F("net") + F("tax")), name="billing_line_adds_up"),
            models.CheckConstraint(condition=Q(covered__gte=0, covered__lte=F("quantity")), name="billing_line_covered_range"),
        ]


class CreditNote(AppendOnlyRecord):
    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="credit_notes")
    number = models.CharField(max_length=30, editable=False, help_text="CN/2083-84/00001")
    fiscal_year = models.CharField(max_length=7, editable=False)
    reason = models.CharField(max_length=250)
    bill_again = models.BooleanField(default=False, help_text="The charges wait to be billed again.")
    net = money()
    tax = money()
    total = money()

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="billing_credit_note_number_unique"),
            models.CheckConstraint(condition=filled("reason"), name="billing_credit_note_has_reason"),
            models.CheckConstraint(condition=Q(total=F("net") + F("tax"), total__gte=0), name="billing_credit_note_adds_up"),
        ]


class CreditNoteLine(AppendOnlyRecord):
    credit_note = models.ForeignKey(CreditNote, on_delete=models.PROTECT, related_name="lines")
    invoice_line = models.ForeignKey(InvoiceLine, on_delete=models.PROTECT, related_name="credits")
    quantity = models.DecimalField(max_digits=12, decimal_places=2)
    net = money()
    tax = money()
    total = money()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["credit_note", "invoice_line"], name="billing_credit_line_once"),
            models.CheckConstraint(
                condition=Q(quantity__gt=0, total=F("net") + F("tax"), total__gte=0), name="billing_credit_line_valid"),
        ]


class CreditApproval(AppendOnlyRecord):
    """A named person accepts that part of a bill is paid later, by the patient or a payer. The
    newest row counts; zero withdraws it. The debt itself stays."""

    invoice = models.ForeignKey(Invoice, on_delete=models.PROTECT, related_name="credit_approvals")
    payer = models.ForeignKey(Payer, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    amount = money()
    due_date = models.DateField(null=True, blank=True)
    reason = models.CharField(max_length=250)

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.CheckConstraint(
            condition=Q(amount__gte=0) & filled("reason"), name="billing_credit_approval_valid")]


# ---------------------------------------------------------------- money

class CashierShift(FacilityRecord):
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    number = models.CharField(max_length=30, editable=False)
    cashier = models.ForeignKey("identity.User", on_delete=models.PROTECT, related_name="+")
    counter = models.CharField(max_length=60)
    status = models.CharField(max_length=6, choices=Status.choices, default=Status.OPEN)
    opened_at = models.DateTimeField()
    opening_cash = money(help_text="Cash in the drawer at the start.")
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey("identity.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    expected_cash = money(null=True, blank=True)
    counted_cash = money(null=True, blank=True)
    variance = money(null=True, blank=True, help_text="Counted minus expected.")
    variance_reason = models.CharField(max_length=300, blank=True)
    handed_to = models.ForeignKey("identity.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-opened_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="billing_shift_number_unique"),
            models.UniqueConstraint(fields=["cashier"], condition=Q(status="open"), name="billing_cashier_one_open_shift"),
            models.UniqueConstraint(fields=["facility", "counter"], condition=Q(status="open"), name="billing_counter_one_open_shift"),
            models.CheckConstraint(condition=Q(opening_cash__gte=0) & filled("counter"), name="billing_shift_opening_valid"),
            models.CheckConstraint(
                condition=Q(status="open", closed_at__isnull=True)
                | Q(status="closed", closed_at__isnull=False, expected_cash__isnull=False, counted_cash__gte=0,
                    variance=F("counted_cash") - F("expected_cash")), name="billing_shift_close_complete"),
            models.CheckConstraint(
                condition=Q(variance__isnull=True) | Q(variance=0) | filled("variance_reason"), name="billing_variance_has_reason"),
            models.CheckConstraint(
                condition=Q(handed_to__isnull=True) | ~Q(handed_to=F("cashier")), name="billing_handover_to_another"),
        ]


class ShiftAcceptance(AppendOnlyRecord):
    """The person named in the handover counted the cash and took it."""

    shift = models.OneToOneField(CashierShift, on_delete=models.PROTECT, related_name="acceptance")
    counted_cash = money()
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        constraints = [models.CheckConstraint(condition=Q(counted_cash__gte=0), name="billing_acceptance_nonnegative")]


class Receipt(AppendOnlyRecord):
    """Money that crossed the counter, in or out. `to_invoice` + `to_deposit` = `amount`."""

    class Kind(models.TextChoices):
        PAYMENT = "payment", "Payment"
        DEPOSIT = "deposit", "Deposit received"
        REFUND = "refund", "Bill refund"
        DEPOSIT_REFUND = "deposit_refund", "Deposit refund"

    PREFIX = {"payment": "RCT", "deposit": "DEP", "refund": "RFD", "deposit_refund": "DRF"}
    OUT = ("refund", "deposit_refund")

    number = models.CharField(max_length=30, editable=False)
    kind = models.CharField(max_length=14, choices=Kind.choices)
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="receipts")
    invoice = models.ForeignKey(Invoice, null=True, blank=True, on_delete=models.PROTECT, related_name="receipts")
    payer = models.ForeignKey(Payer, null=True, blank=True, on_delete=models.PROTECT, related_name="receipts",
                              help_text="Set when an organisation, not the patient, paid.")
    shift = models.ForeignKey(CashierShift, null=True, blank=True, on_delete=models.PROTECT, related_name="receipts")
    amount = money()
    to_invoice = money(default=0)
    to_deposit = money(default=0)
    cash = money(default=0, help_text="The part paid in cash.")
    note = models.CharField(max_length=250, blank=True)
    request_key = models.CharField(max_length=80, help_text="Idempotency-Key of the request.")
    fingerprint = models.CharField(max_length=64)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="billing_receipt_number_unique"),
            models.UniqueConstraint(fields=["facility", "request_key"], name="billing_receipt_once_per_request"),
            models.CheckConstraint(
                condition=Q(amount__gt=0, to_invoice__gte=0, to_deposit__gte=0, amount=F("to_invoice") + F("to_deposit"),
                            cash__gte=0, cash__lte=F("amount")), name="billing_receipt_adds_up"),
            models.CheckConstraint(condition=Q(to_invoice=0) | Q(invoice__isnull=False), name="billing_receipt_names_invoice"),
            models.CheckConstraint(condition=Q(cash=0) | Q(shift__isnull=False), name="billing_cash_belongs_to_shift"),
        ]
        indexes = [models.Index(fields=["facility", "-created_at"], name="billing_receipt_list_idx")]


class ReceiptTender(AppendOnlyRecord):
    class Method(models.TextChoices):
        CASH = "cash", "Cash"
        CARD = "card", "Card"
        QR = "qr", "QR or mobile wallet, checked at the counter"
        BANK = "bank", "Bank transfer"
        CHEQUE = "cheque", "Cheque"

    receipt = models.ForeignKey(Receipt, on_delete=models.PROTECT, related_name="tenders")
    method = models.CharField(max_length=6, choices=Method.choices)
    amount = money()
    reference = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0), name="billing_tender_positive"),
            models.CheckConstraint(condition=Q(method="cash") | filled("reference"), name="billing_tender_has_reference"),
        ]


class DepositEntry(AppendOnlyRecord):
    """The patient's advance money at this facility. The balance is the sum of `amount`."""

    class Kind(models.TextChoices):
        RECEIVED = "received", "Received"
        ADVANCE = "advance", "Paid above the bill"
        APPLIED = "applied", "Used for a bill"
        FROM_BILL = "from_bill", "Kept from an overpaid bill"
        REFUNDED = "refunded", "Refunded"

    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="deposit_entries")
    kind = models.CharField(max_length=9, choices=Kind.choices)
    amount = money(help_text="Positive adds to the balance.")
    receipt = models.OneToOneField(Receipt, null=True, blank=True, on_delete=models.PROTECT, related_name="deposit_entry")
    invoice = models.ForeignKey(Invoice, null=True, blank=True, on_delete=models.PROTECT, related_name="deposit_entries")
    request_key = models.CharField(max_length=80, blank=True)
    fingerprint = models.CharField(max_length=64, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(kind__in=["received", "advance"], amount__gt=0, receipt__isnull=False, invoice__isnull=True)
                           | Q(kind="refunded", amount__lt=0, receipt__isnull=False, invoice__isnull=True)
                           | Q(kind="applied", amount__lt=0, receipt__isnull=True, invoice__isnull=False)
                           | Q(kind="from_bill", amount__gt=0, receipt__isnull=True, invoice__isnull=False)),
                name="billing_deposit_entry_valid"),
            models.UniqueConstraint(
                fields=["facility", "request_key"], condition=filled("request_key"), name="billing_deposit_once_per_request"),
        ]
        indexes = [models.Index(fields=["facility", "patient"], name="billing_deposit_patient_idx")]


class Refund(FacilityRecord):
    """Money to give back, for an overpaid bill (`invoice` set) or from the deposit. Above the
    facility's limit another person approves it before a cashier pays."""

    class Status(models.TextChoices):
        REQUESTED = "requested", "Waiting for approval"
        APPROVED = "approved", "Ready to pay"
        PAID = "paid", "Paid"
        REJECTED = "rejected", "Rejected"
        WITHDRAWN = "withdrawn", "Withdrawn"

    OPEN = ("requested", "approved")

    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="refunds")
    invoice = models.ForeignKey(Invoice, null=True, blank=True, on_delete=models.PROTECT, related_name="refunds")
    amount = money()
    reason = models.CharField(max_length=250)
    status = models.CharField(max_length=9, choices=Status.choices)
    needs_approval = models.BooleanField()
    decided_by = models.ForeignKey("identity.User", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=250, blank=True)
    receipt = models.OneToOneField(Receipt, null=True, blank=True, on_delete=models.PROTECT, related_name="refund")

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount__gt=0) & filled("reason"), name="billing_refund_valid"),
            models.CheckConstraint(
                condition=Q(status="paid", receipt__isnull=False) | (~Q(status="paid") & Q(receipt__isnull=True)),
                name="billing_refund_paid_has_receipt"),
            models.CheckConstraint(
                condition=Q(needs_approval=False) | ~Q(status__in=["approved", "paid"])
                | (Q(decided_by__isnull=False) & ~Q(decided_by=F("created_by"))), name="billing_refund_two_people"),
        ]
