"""Shifts, payments, refunds and deposits."""
from decimal import Decimal
from uuid import uuid4

from django.db import DatabaseError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from apps.billing import cashdesk, selectors
from apps.billing.base import BillingConflict, BillingError
from apps.billing.gateways import GATEWAYS
from apps.billing.models import CashierShift, DepositEntry, Receipt, Refund
from apps.billing.tests_base import BillingBase, cash

D = Decimal


class PaymentTests(BillingBase, TestCase):
    def setUp(self):
        super().setUp()
        self.bill = self.invoice("1000")

    def test_payment_needs_an_open_shift_and_a_finalised_invoice(self):
        with self.assertRaisesRegex(BillingError, "Open your cashier shift"):
            self.pay(self.bill, 100)
        self.shift(self.cashier2)
        with self.assertRaisesRegex(BillingError, "Open your cashier shift"):
            self.pay(self.bill, 100)
        self.shift()
        self.charge()
        with self.assertRaisesRegex(BillingConflict, "still a draft"):
            self.pay(self.draft(), 100)

    def test_part_and_split_payment(self):
        shift = self.shift()
        with self.assertRaisesRegex(BillingError, "reference number"):
            self.pay(self.bill, 0, tenders=[{"method": "card", "amount": D("100")}])
        receipt, _ = self.pay(self.bill, 0, tenders=[*cash(100), {"method": "qr", "amount": D("250.50"), "reference": "TX-9"}])
        self.assertEqual((receipt.number[:4], receipt.amount, receipt.cash, receipt.shift), ("RCT/", D("350.50"), D("100"), shift))
        self.assertEqual(self.balance(self.bill), D("649.50"))
        self.assertEqual(selectors.shift_totals(shift)["expected_cash"], D("100"))
        with self.assertRaises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("UPDATE billing_receipt SET amount = 1")

    def test_the_same_key_pays_once(self):
        self.shift()
        path, body = f"cashier/invoices/{self.bill.pk}/payments/", {"tenders": [{"method": "cash", "amount": "400"}]}
        self.api(self.cashier, "post", path, body, expect=400)
        first = self.api(self.cashier, "post", path, body, expect=201, key="same-key-1")
        self.assertEqual(self.api(self.cashier, "post", path, body, expect=200, key="same-key-1")["number"], first["number"])
        self.api(self.cashier, "post", path, {"tenders": [{"method": "cash", "amount": "1"}]}, expect=409, key="same-key-1")
        self.assertEqual((Receipt.objects.count(), self.balance(self.bill)), (1, D("600")))

    def test_more_than_the_balance_only_as_a_recorded_deposit(self):
        self.shift()
        with self.assertRaisesRegex(BillingError, "Only 1000.00 is due"):
            self.pay(self.bill, 1500)
        receipt, _ = self.pay(self.bill, 1500, keep_excess=True)
        self.assertEqual((receipt.to_invoice, receipt.to_deposit, self.balance(self.bill)), (D("1000"), D("500"), 0))
        self.assertEqual(selectors.deposit_balance(self.facility, self.who.pk), D("500"))
        with self.assertRaisesRegex(BillingConflict, "Nothing is due"):
            self.pay(self.bill, 1)

    def test_a_payment_away_from_the_counter_is_never_cash(self):
        with self.assertRaisesRegex(BillingError, "cashier counter"):
            self.pay(self.bill, 100, at_counter=False)
        receipt, _ = self.pay(self.bill, 0, at_counter=False, tenders=[{"method": "bank", "amount": D("900"), "reference": "REM-1"}])
        self.assertIsNone(receipt.shift)

    def test_gateways_are_off(self):
        rows = self.api(self.cashier, "get", "cashier/gateways/")
        self.assertEqual({row["code"]: row["is_enabled"] for row in rows}, {"esewa": False, "khalti": False, "fonepay": False})
        for gateway in GATEWAYS.values():
            with self.assertRaisesRegex(BillingError, "not connected"):
                gateway.start(invoice=self.bill, amount=D("1"))
            with self.assertRaises(BillingError):
                gateway.verify(payload={})


class RefundTests(BillingBase, TestCase):
    def setUp(self):
        super().setUp()
        self.shift(opening="100")
        self.bill = self.invoice("1000")
        self.pay(self.bill, 1000)
        self.credit(self.bill, quantities={self.bill.lines.get().pk: D("0.7")})

    def ask(self, amount, user=None, **changes):
        return cashdesk.request_refund(**{"facility": self.facility, "invoice_id": self.bill.pk, "amount": D(str(amount)),
                                          "reason": "Not done", "user": user or self.cashier, **changes})

    def give(self, refund, amount=None, user=None, **changes):
        return cashdesk.pay_refund(**{"facility": self.facility, "refund_id": refund.pk, "tenders": cash(amount or refund.amount),
                                      "key": str(uuid4()), "user": user or self.cashier, **changes})

    def test_only_what_was_overpaid_and_only_once(self):
        with self.assertRaisesRegex(BillingError, "At most 700.00"):
            self.ask("700.01")
        refund = self.ask(500)
        self.assertEqual((refund.status, refund.needs_approval), ("approved", False))
        with self.assertRaisesRegex(BillingError, "At most 200.00"):  # 500 is set aside
            self.ask(300)
        with self.assertRaisesRegex(BillingError, "Pay exactly"):
            self.give(refund, 499)
        receipt, _ = self.give(refund, key="refund-key")
        self.assertEqual(self.give(refund, key="refund-key"), (receipt, False))
        with self.assertRaisesRegex(BillingConflict, "already paid"):
            self.give(refund)
        self.assertEqual((receipt.number[:4], self.balance(self.bill)), ("RFD/", D("-200")))

    def test_above_the_daily_limit_another_person_approves(self):
        self.give(self.ask(400))
        refund = self.ask(200, user=self.cashier)  # 600 in one day: splitting does not help
        self.assertEqual(refund.status, "requested")
        with self.assertRaises(BillingConflict):
            self.give(refund)
        path = f"billing/refunds/{refund.pk}/decision/"
        self.api(self.cashier2, "post", path, {"approve": True}, expect=403)
        with self.assertRaisesRegex(BillingError, "Another person"):
            cashdesk.decide_refund(facility=self.facility, refund_id=refund.pk, approve=True, user=self.cashier)
        self.api(self.accountant, "post", path, {"approve": True})
        self.shift(self.accountant)
        with self.assertRaisesRegex(BillingError, "cannot also pay"):
            self.give(refund, user=self.accountant)
        self.give(refund)

    def test_rejected_and_withdrawn_refunds_free_the_money(self):
        refund = self.ask(700)
        self.api(self.accountant, "post", f"billing/refunds/{refund.pk}/decision/", {"approve": False}, expect=400)
        self.api(self.accountant, "post", f"billing/refunds/{refund.pk}/decision/", {"approve": False, "note": "Wrong bill"})
        refund = self.ask(700)
        self.api(self.cashier, "post", f"cashier/refunds/{refund.pk}/withdraw/")
        self.assertEqual(selectors.refundable(self.bill), D("700"))

    def test_the_drawer_must_hold_the_cash(self):
        self.shift(self.cashier2)
        with self.assertRaisesRegex(BillingError, "not enough cash"):
            self.give(self.ask(10), user=self.cashier2)

    def test_an_overpaid_bill_can_become_deposit(self):
        path = f"deposits/invoices/{self.bill.pk}/keep/"
        self.api(self.cashier, "post", path, {"amount": "701"}, expect=400, key="keep-key-0")
        for expect in (201, 200):
            self.assertEqual(self.api(self.cashier, "post", path, {"amount": "700"}, expect=expect, key="keep-key-1")["balance"], "0.00")
        self.assertEqual(selectors.deposit_balance(self.facility, self.who.pk), D("700"))


class DepositTests(BillingBase, TestCase):
    def setUp(self):
        super().setUp()
        self.shift()
        self.bill = self.invoice("1000")
        self.deposit(1500)

    def test_use_for_a_bill_then_refund_the_rest(self):
        path = f"deposits/invoices/{self.bill.pk}/apply/"
        self.api(self.cashier, "post", path, {"amount": "1001"}, expect=400, key="apply-key-0")
        for expect in (201, 200):
            self.assertEqual(self.api(self.cashier, "post", path, {"amount": "1000"}, expect=expect, key="apply-key-1")["balance"], "0.00")
        base = f"deposits/patients/{self.who.pk}/"
        self.api(self.cashier, "post", base + "refunds/", {"amount": "501", "reason": "x"}, expect=400)
        refund = self.api(self.cashier, "post", base + "refunds/", {"amount": "500", "reason": "Going home"}, expect=201)
        self.assertEqual(self.api(self.cashier, "get", base)["available"], "0.00")
        self.api(self.cashier, "post", f"cashier/refunds/{refund['id']}/pay/", {"tenders": [{"method": "cash", "amount": "500"}]},
                 expect=201, key="pay-key-1")
        account = self.api(self.cashier, "get", base)
        self.assertEqual((account["balance"], [row["kind"] for row in account["entries"]]), ("0.00", ["refunded", "applied", "received"]))

    def test_money_promised_as_a_refund_cannot_be_used(self):
        cashdesk.request_refund(facility=self.facility, patient_id=self.who.pk, amount=D("1000"), reason="x", user=self.cashier)
        with self.assertRaisesRegex(BillingError, "Only 500.00"):
            cashdesk.apply_deposit(facility=self.facility, invoice_id=self.bill.pk, amount=D("501"), key="some-key-1", user=self.cashier)

    def test_a_large_deposit_refund_needs_the_deposit_approver(self):
        refund = cashdesk.request_refund(facility=self.facility, patient_id=self.who.pk, amount=D("501"), reason="x", user=self.cashier)
        self.assertEqual(refund.status, "requested")
        self.api(self.accountant, "post", f"billing/refunds/{refund.pk}/decision/", {"approve": True})
        self.assertEqual(DepositEntry.objects.count(), 1)


class ShiftTests(BillingBase, TestCase):
    def close(self, shift, counted, user=None, expect=200, **body):
        return self.api(user or self.cashier, "post", f"cashier/shifts/{shift.pk}/close/", {"counted_cash": counted, **body}, expect=expect)

    def test_count_variance_and_handover(self):
        shift = self.shift(opening="200")
        self.pay(self.invoice("1000"), 1000)
        self.assertIn("50.00 short of the expected 1200.00", self.close(shift, "1150", expect=400)["detail"])
        self.close(shift, "1150", expect=400, variance_reason="Change error", handed_to_id=self.nurse.pk)
        self.close(shift, "1150", expect=400, variance_reason="Change error", handed_to_id=self.cashier.pk)
        done = self.close(shift, "1150", variance_reason="Change error", handed_to_id=self.cashier2.pk)
        self.assertEqual((done["expected_cash"], done["variance"], done["handed_to_name"]), ("1200.00", "-50.00", "Synthetic cashier2"))
        self.close(shift, "1200", expect=409)
        with self.assertRaises(DatabaseError), transaction.atomic():
            CashierShift.objects.update(counted_cash=1200, variance=0)
        path = f"cashier/shifts/{shift.pk}/accept/"
        self.api(self.accountant, "post", path, {"counted_cash": "1150"}, expect=400)
        self.api(self.cashier2, "post", path, {"counted_cash": "1100"}, expect=400)
        self.assertEqual(self.api(self.cashier2, "post", path, {"counted_cash": "1150"})["acceptance"]["recorded_by_name"], "Synthetic cashier2")
        self.api(self.cashier2, "post", path, {"counted_cash": "1150"}, expect=409)

    def test_one_open_shift_per_cashier_and_counter(self):
        self.shift(counter="Main")
        with self.assertRaises(BillingConflict):
            self.shift(counter="Second")
        with self.assertRaises(BillingConflict):
            self.shift(self.cashier2, counter="Main")

    def test_shifts_are_private_except_to_an_overseer(self):
        shift = self.shift()
        self.assertEqual(self.api(self.cashier2, "get", "cashier/shifts/"), [])
        self.api(self.cashier2, "get", f"cashier/shifts/{shift.pk}/", expect=404)
        self.close(shift, "0", user=self.cashier2, expect=404)
        self.assertEqual(len(self.api(self.accountant, "get", "cashier/shifts/")), 1)
        self.assertEqual(self.close(shift, "0", user=self.accountant)["closed_by_name"], "Synthetic accounts")

    def test_my_shift_lists_receipts_and_people(self):
        self.assertIsNone(self.api(self.cashier, "get", "cashier/my-shift/")["shift"])
        self.api(self.cashier, "post", "cashier/my-shift/", {"counter": "Main", "opening_cash": "0"}, expect=201)
        self.pay(self.invoice("10"), 10)
        data = self.api(self.cashier, "get", "cashier/my-shift/")
        self.assertEqual((data["shift"]["drawer_cash"], len(data["shift"]["receipts"])), ("10.00", 1))
        names = [row["name"] for row in data["people"]]
        self.assertIn("Synthetic cashier2", names)
        self.assertNotIn("Synthetic cashier", names)
        self.assertNotIn("Synthetic nurse", names)
        self.assertEqual(Refund.objects.count(), 0)
        self.assertEqual(Receipt.objects.get().created_at.date(), timezone.now().date())
