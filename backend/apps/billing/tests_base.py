"""Synthetic money: prices and limits here are test data, not hospital data."""
from decimal import Decimal
from uuid import uuid4

from django.utils import timezone

from apps.billing import cashdesk, invoices, pricing, selectors
from apps.billing.models import Invoice
from apps.charges.services import capture_charge
from apps.core.modules import set_module_enabled
from apps.ipd.tests_base import IpdBase

D = Decimal


def cash(amount):
    return [{"method": "cash", "amount": D(str(amount))}]


class BillingBase(IpdBase):
    """Mix into TestCase or TransactionTestCase."""

    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "deposits", True)
        self.accountant = self.staff("accounts", "Accounts manager")
        self.cashier2 = self.staff("cashier2", "Cashier / billing")
        self.settings()
        self.xray = self.service("XRAY", "X-ray chest", price="1000")
        self.who = self.patient()

    def settings(self, facility=None, **changes):
        return pricing.save_settings(**{
            "facility": facility or self.facility, "user": self.admin, "legal_name": "Synthetic Hospital", "address": "Synthetic road 1",
            "tax_number": "000000000", "medicine_tax_id": None, "discount_limit_percent": D("10"), "refund_limit": D("500"),
            "low_deposit_level": D("2000"), **changes})

    def service(self, code, name=None, price=None, head="other", tax=None, facility=None):
        return pricing.save_service(
            facility=facility or self.facility, user=self.admin, code=code, name=name or code, head=head, tax_id=tax and tax.pk,
            price=None if price is None else D(price), effective_from=timezone.localdate().replace(day=1, month=1))

    def charge(self, code="XRAY", quantity="1", patient=None, **changes):
        return capture_charge(**{
            "facility": self.facility, "patient": patient or self.who, "source_module": "radiology", "source_type": "study",
            "source_id": uuid4(), "service_code": code, "description": code.title(), "quantity": quantity, **changes})

    def draft(self, patient=None, **changes) -> Invoice:
        return invoices.create_draft(facility=self.facility, patient_id=(patient or self.who).pk, user=self.cashier, **changes)

    def finalise(self, invoice, user=None):
        return invoices.finalise(facility=self.facility, invoice_id=invoice.pk, version=invoice.version, user=user or self.cashier)

    def invoice(self, *amounts, patient=None, **changes) -> Invoice:
        """A finalised invoice with one line per amount."""
        for amount in amounts or ("1000",):
            code = f"T{amount}".replace(".", "-")
            if not pricing.ServiceItem.objects.filter(facility=self.facility, code=code).exists():
                self.service(code, price=amount)
            self.charge(code, patient=patient)
        return self.finalise(self.draft(patient, **changes))

    def shift(self, user=None, opening="0", counter=None):
        user = user or self.cashier
        return cashdesk.open_shift(facility=self.facility, counter=counter or user.username, opening_cash=D(opening), user=user)

    def pay(self, invoice, amount, user=None, key=None, **changes):
        return cashdesk.take_payment(**{
            "facility": self.facility, "invoice_id": invoice.pk, "tenders": cash(amount), "key": key or str(uuid4()),
            "user": user or self.cashier, **changes})

    def deposit(self, amount, patient=None, user=None, key=None):
        return cashdesk.receive_deposit(facility=self.facility, patient_id=(patient or self.who).pk, tenders=cash(amount),
                                        key=key or str(uuid4()), user=user or self.cashier)

    def credit(self, invoice, reason="Entered wrongly", user=None, **changes):
        return invoices.issue_credit_note(facility=self.facility, invoice_id=invoice.pk, reason=reason, user=user or self.accountant, **changes)

    def balance(self, invoice):
        return selectors.balances(invoice)["balance"]

    def api(self, user, method, path, body=None, expect=200, key=None, **kwargs):
        client = self.client_for(user, **kwargs)
        extra = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
        response = getattr(client, method)(f"/api/v1/{path}", body, format="json", **extra)
        self.assertEqual(response.status_code, expect, getattr(response, "data", response))
        return response.data
