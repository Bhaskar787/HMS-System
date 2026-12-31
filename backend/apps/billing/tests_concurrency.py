"""Real PostgreSQL races on numbers, balances, deposits and the cash drawer."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections
from django.test import TransactionTestCase

from apps.billing import cashdesk, selectors
from apps.billing.models import CashierShift, CreditNote, Invoice, InvoiceLine, Receipt
from apps.billing.tests_base import BillingBase, cash
from apps.charges.models import PendingCharge
from apps.charges.services import cancel_charge
from apps.core.errors import ModuleLockedError
from apps.core.modules import is_module_enabled, set_module_enabled

D = Decimal
REFUSALS = (ValidationError, ModuleLockedError)


class BillingConcurrencyTests(BillingBase, TransactionTestCase):
    def race(self, *functions):
        """Run all at once and return those that succeeded. Anything but a readable refusal (a deadlock, say) fails."""
        barrier = Barrier(len(functions), timeout=20)

        def run(function):
            close_old_connections()
            try:
                barrier.wait()
                return function()
            except REFUSALS as problem:
                return problem
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return [row for row in pool.map(run, functions) if not isinstance(row, Exception)]

    def test_numbers_have_no_gap_and_one_draft_is_finalised_once(self):
        people = [self.patient(f"Racer {word}") for word in ("One", "Two", "Three")]
        drafts = []
        for person in people:
            self.charge(patient=person)
            drafts.append(self.draft(person))
        self.race(*[lambda row=row: self.finalise(row) for row in drafts for _ in range(2)])
        self.assertEqual(sorted(int(row.number[-5:]) for row in Invoice.objects.all()), [1, 2, 3])

    def test_a_charge_is_billed_or_cancelled_never_both(self):
        charge = self.charge()
        draft = self.draft()
        self.race(lambda: self.finalise(draft),
                  lambda: cancel_charge(facility=self.facility, charge_id=charge.pk, reason="x", actor=None))
        charge.refresh_from_db()
        draft.refresh_from_db()
        self.assertEqual((charge.status == "billed", draft.status == "finalised"), (draft.status == "finalised", charge.status == "billed"))

    def test_two_drafts_never_take_the_same_charge(self):
        self.charge()
        self.assertEqual(len(self.race(*[self.draft] * 4)), 1)
        self.assertEqual((Invoice.objects.count(), InvoiceLine.objects.count()), (1, 1))

    def test_payments_never_exceed_the_balance(self):
        self.shift()
        self.shift(self.cashier2)
        bill = self.invoice("1000")
        done = self.race(*[lambda user=user: self.pay(bill, 400, user=user) for user in (self.cashier, self.cashier2) * 2])
        self.assertEqual((len(done), self.balance(bill)), (2, D("200")))

    def test_the_same_request_sent_twice_pays_once(self):
        self.shift()
        bill = self.invoice("1000")
        done = self.race(*[lambda: self.pay(bill, 100, key="double-click")] * 3)
        self.assertEqual((len(done), sum(created for _, created in done), Receipt.objects.count()), (3, 1, 1))

    def test_a_deposit_is_never_spent_twice(self):
        self.shift()
        self.deposit(1000)
        bills = [self.invoice("800"), self.invoice("700")]

        def use(bill, amount):
            return lambda: cashdesk.apply_deposit(facility=self.facility, invoice_id=bill.pk, amount=D(amount), key=str(uuid4()), user=self.cashier)

        done = self.race(use(bills[0], 800), use(bills[1], 700), lambda: cashdesk.request_refund(
            facility=self.facility, patient_id=self.who.pk, amount=D("600"), reason="x", user=self.cashier))
        self.assertEqual(len(done), 1)
        self.assertGreaterEqual(selectors.deposit_available(self.facility, self.who.pk), 0)

    def test_a_refund_is_paid_once(self):
        self.shift(opening="500")
        self.shift(self.cashier2, opening="500")
        self.deposit(300)
        refund = cashdesk.request_refund(facility=self.facility, patient_id=self.who.pk, amount=D("300"), reason="x", user=self.cashier)
        done = self.race(*[lambda user=user: cashdesk.pay_refund(
            facility=self.facility, refund_id=refund.pk, tenders=cash(300), key=str(uuid4()), user=user) for user in (self.cashier, self.cashier2)])
        self.assertEqual((len(done), selectors.deposit_balance(self.facility, self.who.pk)), (1, 0))

    def test_a_payment_is_counted_or_refused_when_the_shift_closes(self):
        shift, bill = self.shift(), self.invoice("1000")
        self.race(lambda: self.pay(bill, 100), lambda: cashdesk.close_shift(
            facility=self.facility, shift_id=shift.pk, counted_cash=D("100"), variance_reason="counted", user=self.cashier))
        shift.refresh_from_db()
        self.assertEqual(shift.status, "closed")
        self.assertEqual(shift.expected_cash, sum(row.cash for row in Receipt.objects.all()))
        self.assertEqual(selectors.shift_totals(shift)["expected_cash"], shift.expected_cash)

    def test_one_shift_opens(self):
        self.assertEqual(len(self.race(lambda: self.shift(counter="A"), lambda: self.shift(counter="B"))), 1)
        self.assertEqual(len(self.race(lambda: self.shift(self.cashier2, counter="C"), lambda: self.shift(self.accountant, counter="C"))), 1)
        self.assertEqual(CashierShift.objects.count(), 2)

    def test_a_line_is_credited_once(self):
        bill = self.invoice("1000")
        self.race(*[lambda: self.credit(bill)] * 3)
        self.assertEqual((CreditNote.objects.count(), self.balance(bill)), (1, 0))

    def test_a_module_is_never_switched_off_under_an_open_bill(self):
        self.charge()
        self.race(self.draft, lambda: set_module_enabled(self.facility, "billing", False))
        self.assertTrue(is_module_enabled(self.facility, "billing") or not Invoice.objects.exists())
        self.assertEqual(PendingCharge.objects.get().status, "pending")
