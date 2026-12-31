"""Prices, drafts, finalising, discounts, credit notes, credit and settlement."""
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.db import DatabaseError, transaction
from django.test import SimpleTestCase, TestCase
from django.utils import timezone

from apps.billing import cashdesk, invoices, money, pricing, selectors
from apps.billing.base import BillingConflict, BillingError
from apps.billing.models import CreditNote, Invoice, InvoiceLine, Receipt
from apps.billing.tests_base import BillingBase, cash
from apps.charges.models import PendingCharge
from apps.charges.services import cancel_charge, release_source
from apps.core.errors import AppendOnlyError, ModuleLockedError
from apps.core.models import SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.ipd import discharge
from apps.ipd.services import IpdConflict
from apps.patients import merge_services
from apps.stores.services import current_bs_fiscal_year

D = Decimal


class MoneyTests(SimpleTestCase):
    def test_rounding_is_half_up_to_the_paisa(self):
        self.assertEqual([str(money.rounded(D(x))) for x in ("1.005", "1.004", "2.675", "1")], ["1.01", "1.00", "2.68", "1.00"])

    def test_a_shared_discount_adds_up_and_never_exceeds_a_line(self):
        for weights, total in ((["33.33", "33.33", "33.34"], "10"), (["0.01"] * 7, "0.03"), (["5", "0", "5"], "10"), (["0"], "0")):
            weights = [D(x) for x in weights]
            parts = money.share(D(total), weights)
            self.assertEqual(sum(parts), D(total))
            self.assertTrue(all(0 <= part <= weight for part, weight in zip(parts, weights)), parts)

    def test_tax_inside_and_on_top_of_the_price(self):
        self.assertEqual(money.tax_split(D("113"), D("13"), True), (D("100.00"), D("13.00")))
        self.assertEqual(money.tax_split(D("100"), D("13"), False), (D("100"), D("13.00")))
        net, tax = money.tax_split(D("99.99"), D("13"), True)
        self.assertEqual(net + tax, D("99.99"))


class PriceTests(BillingBase, TestCase):
    def quote(self, charge, payer=None):
        return pricing.PriceBook(self.facility).quote(charge, payer and payer.pk)

    def test_the_newest_price_whose_date_has_come_counts(self):
        today = timezone.localdate()
        scope = {"facility": self.facility, "service_id": self.xray.pk, "user": self.admin}
        pricing.set_price(amount=D("1200"), effective_from=today - timedelta(days=5), **scope)
        pricing.set_price(amount=D("1500"), effective_from=today + timedelta(days=5), **scope)
        old = self.charge(occurred_at=timezone.now() - timedelta(days=8))
        self.assertEqual((self.quote(old).unit_price, self.quote(self.charge()).unit_price), (D("1000"), D("1200")))
        pricing.set_price(amount=None, effective_from=today, **scope)
        self.assertIsNone(self.quote(self.charge()).unit_price)

    def test_a_payer_tariff_wins_and_falls_back_to_the_general_price(self):
        payer = pricing.save_payer(facility=self.facility, user=self.admin, code="SSF", name="Synthetic scheme", kind="government")
        charge = self.charge()
        self.assertEqual(self.quote(charge, payer).unit_price, D("1000"))
        pricing.set_price(facility=self.facility, service_id=self.xray.pk, amount=D("700"), payer_id=payer.pk, user=self.admin)
        self.assertEqual((self.quote(charge, payer).unit_price, self.quote(charge).unit_price), (D("700"), D("1000")))
        self.assertEqual(self.draft(payer_id=payer.pk).total, D("700"))

    def test_a_missing_price_is_shown_and_never_billed_at_zero(self):
        self.charge("UNKNOWN")
        invoice = self.draft()
        self.assertIsNone(invoice.lines.get().unit_price)
        with self.assertRaisesRegex(BillingError, "No price is set for UNKNOWN"):
            self.finalise(invoice)
        row = self.api(self.cashier, "get", "billing/unpriced/")[0]
        self.assertEqual((row["code"], row["waiting"]), ("UNKNOWN", 1))
        self.service("UNKNOWN", price="0")  # a zero the hospital entered is a decision
        invoice = invoices.update_draft(facility=self.facility, invoice_id=invoice.pk, version=invoice.version, user=self.cashier)
        self.assertEqual(self.finalise(invoice).total, 0)

    def test_a_price_fixed_by_the_source_still_needs_a_tax_decision(self):
        medicine = self.charge("DRUG-1", source_module="pharmacy", unit_price="12.50", quantity="10")
        self.assertEqual((self.quote(medicine).unit_price, self.quote(medicine).problem), (D("12.50"), ""))
        other = self.charge("KIT", unit_price="99")
        self.assertIn("how it is taxed", self.quote(other).problem)
        vat = pricing.add_tax(facility=self.facility, user=self.admin, name="VAT", rate=D("13"), is_inclusive=True)
        self.settings(medicine_tax_id=vat.pk)
        cancel_charge(facility=self.facility, charge_id=other.pk, reason="x", actor=None)
        invoice = self.draft()
        self.assertEqual((invoice.total, invoice.taxable, invoice.tax), (D("125"), D("110.62"), D("14.38")))

    def test_a_package_covers_its_quantity_and_the_rest_is_billed(self):
        package = self.service("CHECKUP", price="1500", head="package")
        pricing.set_package(facility=self.facility, service_id=package.pk, items=[{"service_id": self.xray.pk, "quantity": D("1")}], user=self.admin)
        self.charge(quantity="3")
        self.charge("CHECKUP")
        invoice = self.finalise(self.draft())
        line = invoice.lines.get(code="XRAY")
        self.assertEqual((invoice.total, line.covered, line.gross), (D("3500"), D("1"), D("2000")))
        with self.assertRaises(BillingError):
            pricing.set_package(facility=self.facility, service_id=package.pk, items=[{"service_id": package.pk, "quantity": D("1")}], user=self.admin)
        self.credit(invoice)
        self.assertEqual(self.balance(invoice), 0)

    def test_setup_rules(self):
        vat = pricing.add_tax(facility=self.facility, user=self.admin, name="VAT", rate=D("13"), is_inclusive=False)
        self.service("TAXED", price="100", tax=vat)
        with self.assertRaisesRegex(BillingConflict, "still used"):
            pricing.retire_tax(facility=self.facility, tax_id=vat.pk, user=self.admin)
        with self.assertRaisesRegex(BillingConflict, "already on the price list"):
            self.service("TAXED")
        self.api(self.admin, "post", "billing/services/", {"code": "Y", "name": "Y", "head": "other"}, expect=400)  # tax not decided


class InvoiceTests(BillingBase, TestCase):
    def test_from_waiting_charges_to_an_immutable_invoice(self):
        vat = pricing.add_tax(facility=self.facility, user=self.admin, name="VAT", rate=D("13"), is_inclusive=False)
        self.service("DRESS", price="33.33", tax=vat)
        self.charge()
        self.charge("DRESS", quantity="3")
        invoice = self.finalise(self.draft())
        self.assertEqual((invoice.gross, invoice.taxable, invoice.tax, invoice.total), (D("1099.99"), D("99.99"), D("13.00"), D("1112.99")))
        self.assertEqual(invoice.number, f"INV/{current_bs_fiscal_year()}/00001")
        self.assertEqual(set(PendingCharge.objects.values_list("status", "billed_reference")), {("billed", invoice.number)})
        self.assertEqual((invoice.patient_name, invoice.patient_uhid), (self.who.name, self.who.uhid))
        for change in (lambda: Invoice.objects.update(total=1), lambda: Invoice.objects.all().delete(),
                       lambda: InvoiceLine.objects.update(total=1), lambda: InvoiceLine.objects.first().delete()):
            with self.assertRaises(DatabaseError), transaction.atomic():
                change()
        with self.assertRaisesRegex(BillingConflict, "Use a credit note"):
            invoices.discard_draft(facility=self.facility, invoice_id=invoice.pk, user=self.cashier)

    def test_a_discarded_draft_uses_no_number_and_frees_its_charges(self):
        self.charge()
        first = self.draft()
        with self.assertRaisesRegex(BillingConflict, "already a draft"):
            self.draft()
        invoices.discard_draft(facility=self.facility, invoice_id=first.pk, user=self.cashier)
        self.assertTrue(self.finalise(self.draft()).number.endswith("/00001"))
        with self.assertRaisesRegex(BillingError, "Nothing is waiting"):
            self.draft()

    def test_a_draft_is_checked_again_when_finalised(self):
        charge = self.charge()
        self.charge()
        invoice = self.draft()
        with self.assertRaisesRegex(BillingConflict, "changed this draft"):
            invoices.finalise(facility=self.facility, invoice_id=invoice.pk, version=99, user=self.cashier)
        pricing.set_price(facility=self.facility, service_id=self.xray.pk, amount=D("900"), user=self.admin)
        with self.assertRaisesRegex(BillingConflict, "Prices changed"):
            self.finalise(invoice)
        invoice = invoices.update_draft(facility=self.facility, invoice_id=invoice.pk, version=invoice.version, user=self.cashier)
        self.assertEqual(invoice.total, D("1800"))
        cancel_charge(facility=self.facility, charge_id=charge.pk, reason="Not done", actor=None)
        with self.assertRaisesRegex(BillingConflict, "was cancelled"):
            self.finalise(invoice)
        invoice = invoices.update_draft(facility=self.facility, invoice_id=invoice.pk, version=invoice.version, user=self.cashier)
        self.assertEqual(self.finalise(invoice).total, D("900"))

    def test_desk_charge_is_added_once_and_a_waiting_charge_can_be_waived_with_approval(self):
        body, path = {"service_id": self.xray.pk, "quantity": "2"}, f"billing/accounts/{self.who.pk}/"
        self.api(self.cashier, "post", path + "charges/", body, expect=400)
        for _ in range(2):
            self.api(self.cashier, "post", path + "charges/", body, expect=201, key="desk-key-1")
        charge = PendingCharge.objects.get()
        self.api(self.cashier, "post", f"billing/charges/{charge.pk}/waive/", {"reason": "x"}, expect=403)
        invoice = self.draft()
        self.api(self.accountant, "post", f"billing/charges/{charge.pk}/waive/", {"reason": "x"}, expect=409)
        invoices.discard_draft(facility=self.facility, invoice_id=invoice.pk, user=self.cashier)
        self.api(self.accountant, "post", f"billing/charges/{charge.pk}/waive/", {"reason": "Staff family"}, expect=204)
        charge.refresh_from_db()
        self.assertEqual(charge.status, "cancelled")


class DiscountTests(BillingBase, TestCase):
    def setUp(self):
        super().setUp()
        self.charge()
        self.bill = self.draft()

    def discount(self, value, kind="percent", user=None, reason="Hardship"):
        self.bill.refresh_from_db()
        self.bill = invoices.set_discount(facility=self.facility, invoice_id=self.bill.pk, version=self.bill.version, kind=kind,
                                          value=D(value), reason=reason, user=user or self.cashier)
        return self.bill

    def decide(self, approve, user):
        self.bill.refresh_from_db()
        self.bill = invoices.decide_discount(facility=self.facility, invoice_id=self.bill.pk, version=self.bill.version, approve=approve, user=user)
        return self.bill

    def test_up_to_the_limit_no_second_person_is_needed(self):
        with self.assertRaisesRegex(BillingError, "Give a reason"):
            self.discount("5", reason=" ")
        for value, kind in (("101", "percent"), ("1000.01", "amount"), ("-1", "amount")):
            with self.assertRaises(BillingError):
                self.discount(value, kind)
        self.assertEqual(self.finalise(self.discount("10")).total, D("900"))

    def test_above_the_limit_another_person_approves_that_exact_discount(self):
        with self.assertRaisesRegex(BillingError, "above the limit"):
            self.finalise(self.discount("100.01", "amount", user=self.accountant))
        with self.assertRaisesRegex(BillingError, "Another person"):
            self.decide(True, self.accountant)
        self.decide(True, self.admin)
        self.bill = self.discount("200", "amount")  # a new discount needs a new approval
        with self.assertRaisesRegex(BillingError, "above the limit"):
            self.finalise(self.bill)
        self.decide(True, self.admin)
        extra = self.charge()
        changed = invoices.update_draft(
            facility=self.facility, invoice_id=self.bill.pk, version=self.bill.version, user=self.cashier,
            charge_ids=[self.bill.lines.get().charge_id, extra.pk])
        self.assertIsNone(changed.discount_approved_by)
        done = self.finalise(changed)  # 200 of 2000 is within the limit
        self.assertEqual(done.total, D("1800"))

    def test_a_rejected_discount_is_removed(self):
        self.discount("50")
        waiting = self.api(self.accountant, "get", "billing/approvals/")["discounts"]
        self.assertEqual([row["id"] for row in waiting], [str(self.bill.pk)])
        self.api(self.cashier, "get", "billing/approvals/", expect=403)
        self.assertEqual(self.decide(False, self.accountant).discount, 0)
        self.assertEqual(self.finalise(self.bill).total, D("1000"))


class CreditNoteTests(BillingBase, TestCase):
    def test_part_by_part_gives_back_exactly_what_was_billed(self):
        vat = pricing.add_tax(facility=self.facility, user=self.admin, name="VAT", rate=D("13"), is_inclusive=False)
        self.service("ODD", price="33.33", tax=vat)
        self.charge("ODD", quantity="3")
        invoice = self.draft()
        invoice = self.finalise(invoices.set_discount(facility=self.facility, invoice_id=invoice.pk, version=invoice.version, kind="amount",
                                                      value=D("1"), reason="x", user=self.cashier))
        line = invoice.lines.get()
        notes = [self.credit(invoice, quantities={line.pk: D("1")}) for _ in range(3)]
        self.assertEqual((sum(row.net for row in notes), sum(row.tax for row in notes), self.balance(invoice)), (line.net, line.tax, 0))
        self.assertEqual([row.number[-5:] for row in notes], ["00001", "00002", "00003"])
        with self.assertRaisesRegex(BillingConflict, "already credited"):
            self.credit(invoice)
        with self.assertRaises(AppendOnlyError):
            notes[0].save()
        with self.assertRaises(DatabaseError), transaction.atomic():
            CreditNote._base_manager.filter(pk=notes[0].pk)._raw_delete("default")

    def test_limits_and_repeated_click(self):
        invoice = self.invoice("500")
        path, line = f"billing/invoices/{invoice.pk}/credit-notes/", invoice.lines.get()
        self.api(self.cashier, "post", path, {"reason": "x", "credited": "0"}, expect=403)
        self.api(self.accountant, "post", path, {"reason": "", "credited": "0"}, expect=400)
        self.api(self.accountant, "post", path, {"reason": "x", "credited": "0", "lines": [{"line_id": line.pk, "quantity": "2"}]}, expect=400)
        body = {"reason": "x", "credited": "0", "lines": [{"line_id": line.pk, "quantity": "0.5"}]}
        self.assertEqual(self.api(self.accountant, "post", path, body, expect=201)["balance"], "250.00")
        self.api(self.accountant, "post", path, body, expect=409)

    def test_a_cancelled_invoice_can_be_billed_again(self):
        invoice = self.invoice("500", "300")
        gone = invoice.lines.get(code="T300").charge
        release_source(facility=self.facility, source_module="radiology", source_type="study", source_id=gone.source_id, reason="Not done")
        account = self.api(self.cashier, "get", f"billing/accounts/{self.who.pk}/")
        self.assertEqual([row["invoice_number"] for row in account["cancelled_after_billing"]], [invoice.number])
        with self.assertRaisesRegex(BillingError, "whole invoice"):
            self.credit(invoice, bill_again=True, quantities={invoice.lines.first().pk: D("1")})
        self.credit(invoice, bill_again=True)
        waiting = PendingCharge.objects.get(status="pending")  # the cancelled work does not come back
        self.assertEqual((waiting.service_code, waiting.replaces.billed_reference), ("T500", invoice.number))
        self.assertEqual(self.finalise(self.draft()).total, D("500"))
        self.assertEqual(self.api(self.cashier, "get", f"billing/accounts/{self.who.pk}/")["cancelled_after_billing"], [])

    def test_credit_is_approved_by_someone_else_and_the_debt_stays(self):
        invoice = self.invoice("500")
        scope = {"facility": self.facility, "invoice_id": invoice.pk, "reason": "Company pays"}
        with self.assertRaisesRegex(BillingError, "Another person"):
            invoices.approve_credit(amount=D("500"), user=self.cashier, **scope)
        with self.assertRaisesRegex(BillingError, "more than what is still due"):
            invoices.approve_credit(amount=D("501"), user=self.admin, **scope)
        invoices.approve_credit(amount=D("500"), user=self.admin, **scope)
        invoices.approve_credit(amount=D("200"), user=self.admin, **scope)
        self.assertEqual(selectors.balances(invoice), {"credited": 0, "paid": 0, "balance": D("500"), "credit_approved": D("200")})
        self.assertEqual([row.pk for row in selectors.receivables(self.facility)], [invoice.pk])


class InpatientTests(BillingBase, TestCase):
    def setUp(self):
        super().setUp()
        self.now = timezone.now()
        self.stay = self.admit(self.who, now=self.now - timedelta(hours=50))
        self.service("IPD-BED-GENERAL", price="800", head="bed")
        self.shift()

    def gate(self):
        return discharge.issue_gate_pass(facility=self.facility, admission_id=self.stay.pk, released_to="self", user=self.desk)

    def test_interim_bill_then_final_bill_never_charges_a_bed_day_twice(self):
        whole = sum(quantity for _, quantity in discharge.bed_time(self.stay, self.now))
        done = sum(quantity for _, quantity in discharge.bed_time(self.stay, self.now, completed_only=True))
        self.assertEqual(whole, done + 1)
        interim = self.finalise(self.draft(admission_id=self.stay.pk))
        self.assertEqual((interim.kind, interim.total), ("ip_interim", 800 * done))
        with self.assertRaisesRegex(BillingError, "Nothing is waiting"):
            self.draft(admission_id=self.stay.pk)
        self.leave(self.stay)
        final = self.finalise(self.draft(admission_id=self.stay.pk))
        self.assertEqual((final.kind, final.total), ("ip_final", 800))
        self.assertEqual(sum(PendingCharge.objects.values_list("quantity", flat=True)), whole)

    def test_charges_go_to_the_stay_they_belong_to(self):
        before = self.charge(occurred_at=self.now - timedelta(days=9))
        during = self.charge(occurred_at=self.now - timedelta(hours=5))
        self.assertEqual([row.pk for row in selectors.waiting_charges(self.facility, self.who.pk)], [before.pk])
        self.assertEqual([row.pk for row in selectors.waiting_charges(self.facility, self.who.pk, self.stay)], [during.pk])
        account = self.api(self.cashier, "get", f"billing/accounts/{self.who.pk}/")
        self.assertEqual([(row["admission"] and row["admission"]["number"], len(row["charges"])) for row in account["groups"]],
                         [(None, 1), (self.stay.encounter.number, 1)])

    def test_emergency_care_before_admission_is_part_of_the_stay(self):
        other = self.patient("Emergency Example")
        request = self.er_request(other)
        stay = self.admit(other, self.b, admission_request_id=request.pk)
        self.assertEqual({row.service_code for row in selectors.waiting_charges(self.facility, other.pk, stay)}, {"ER-REGISTRATION"})

    def test_folio_and_low_deposit_alert(self):
        self.charge(occurred_at=self.now - timedelta(hours=5))
        self.charge("UNKNOWN", occurred_at=self.now - timedelta(hours=5))
        nights = 800 * sum(quantity for _, quantity in discharge.bed_time(self.stay, timezone.now()))
        self.deposit(nights + 1000 + 1999)
        row = self.api(self.cashier, "get", "billing/folios/")[0]
        self.assertEqual((D(row["unbilled"]), row["unpriced"], D(row["left"]), row["is_low"]), (nights + 1000, 1, D("1999"), True))
        self.deposit(1)
        self.assertFalse(self.api(self.cashier, "get", "billing/folios/")[0]["is_low"])
        self.settings(low_deposit_level=None)
        self.assertFalse(self.api(self.cashier, "get", "billing/folios/")[0]["is_low"])

    def test_the_gate_pass_waits_for_the_real_balance(self):
        self.leave(self.stay)
        with self.assertRaisesRegex(IpdConflict, "1 charges are not billed"):
            self.gate()
        bill = self.finalise(self.draft(admission_id=self.stay.pk))
        self.pay(bill, bill.total - 1)
        with self.assertRaisesRegex(IpdConflict, "1.00 is due"):
            self.gate()
        self.pay(bill, 1)
        with self.assertRaisesRegex(IpdConflict, "already cleared"):  # no exception is needed any more
            discharge.approve_settlement(facility=self.facility, admission_id=self.stay.pk, reason="x", user=self.admin)
        row = self.ipd(self.desk, "get", "leaving/")[0]
        self.assertEqual((row["settlement"]["basis"], row["clearance"], row["charges"]), ("paid", None, []))
        self.gate()
        self.assertEqual(SecurityAuditEvent.objects.get(action="ipd.gate_pass.issued").metadata["basis"], "paid")

    def test_approved_credit_opens_the_gate_and_an_older_outpatient_debt_does_not_close_it(self):
        self.charge(occurred_at=self.now - timedelta(days=9))
        self.finalise(self.draft())
        self.leave(self.stay)
        bill = self.finalise(self.draft(admission_id=self.stay.pk))
        scope = {"facility": self.facility, "invoice_id": bill.pk, "reason": "Insurer pays", "user": self.admin}
        invoices.approve_credit(amount=bill.total - 1, **scope)
        with self.assertRaises(IpdConflict):
            self.gate()
        invoices.approve_credit(amount=bill.total, **scope)
        self.assertEqual(selectors.settlements(self.facility, [self.stay.__class__.objects.get()])[self.stay.pk].basis, "credit")
        self.gate()
        self.assertEqual(self.balance(bill), bill.total)

    def test_the_exception_is_audited_with_what_was_open(self):
        self.leave(self.stay)
        self.ipd(self.cashier, "post", f"admissions/{self.stay.pk}/clearance/", {"reason": "x"}, expect=403)
        self.ipd(self.admin, "post", f"admissions/{self.stay.pk}/clearance/", {"reason": "Referred urgently"}, expect=201)
        event = SecurityAuditEvent.objects.get(action="ipd.settlement.approved")
        self.assertEqual(event.metadata, {"basis": "exception", "unbilled": 1, "due": "0.00"})
        self.gate()

    def test_with_billing_off_only_the_exception_counts(self):
        self.leave(self.stay)
        set_module_enabled(self.facility, "billing", False)
        with self.assertRaises(IpdConflict):
            self.gate()
        discharge.approve_settlement(facility=self.facility, admission_id=self.stay.pk, reason="Paper receipt", user=self.admin)
        self.gate()


class ProtectionTests(BillingBase, TestCase):
    def blocked(self, module):
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, module, False)

    def test_modules_stay_on_while_money_is_open(self):
        self.charge()
        bill = self.draft()
        self.blocked("billing")
        bill = self.finalise(bill)
        self.blocked("billing")
        shift = self.shift()
        self.blocked("cashier")
        self.pay(bill, 1200, keep_excess=True)
        self.blocked("deposits")
        refund = cashdesk.request_refund(facility=self.facility, patient_id=self.who.pk, amount=D("200"), reason="x", user=self.cashier)
        cashdesk.pay_refund(facility=self.facility, refund_id=refund.pk, tenders=cash(200), key=str(uuid4()), user=self.cashier)
        cashdesk.close_shift(facility=self.facility, shift_id=shift.pk, counted_cash=D("1000"), user=self.cashier)
        for module in ("deposits", "cashier", "billing"):
            set_module_enabled(self.facility, module, False)

    def test_open_money_blocks_a_patient_merge(self):
        on_file = self.patient("On File")

        def blockers():
            with transaction.atomic():
                state, summary = merge_services.inspect_pair(self.who, on_file, self.facility)
                merge_services.digest(state)
                return " ".join(summary["blockers"])

        self.assertEqual(blockers(), "")
        self.charge()
        self.assertIn("waiting to be billed", blockers())
        bill = self.draft()
        self.assertIn("draft invoice", blockers())
        bill = self.finalise(bill)
        self.assertEqual(blockers(), "An invoice is not settled.")
        self.shift()
        self.pay(bill, 1100, keep_excess=True)
        self.assertEqual(blockers(), "The hospital holds a deposit for the patient.")
        refund = cashdesk.request_refund(facility=self.facility, patient_id=self.who.pk, amount=D("100"), reason="x", user=self.cashier)
        self.assertIn("refund is waiting", blockers())
        cashdesk.pay_refund(facility=self.facility, refund_id=refund.pk, tenders=cash(100), key=str(uuid4()), user=self.cashier)
        self.assertEqual(blockers(), "")

    def test_audit_rows_carry_no_patient_data(self):
        self.shift()
        bill = self.invoice("500")
        self.pay(bill, 500, note="SECRET-NOTE")
        self.credit(bill, reason="SECRET-REASON")
        self.api(self.cashier, "get", f"billing/accounts/{self.who.pk}/")
        rows = SecurityAuditEvent.objects.filter(action__regex="^(billing|cashier|deposits)")
        self.assertGreater(rows.count(), 5)
        text = " ".join(str(row.metadata) for row in rows)
        for secret in ("SECRET", self.who.name, self.who.uhid):
            self.assertNotIn(secret, text)


class RegisterTests(BillingBase, TestCase):
    def test_registers_agree_with_each_other(self):
        """What claims, finance and reports read."""
        vat = pricing.add_tax(facility=self.facility, user=self.admin, name="VAT", rate=D("13"), is_inclusive=False)
        self.service("TAXED", price="100", tax=vat, head="procedure")
        self.charge("TAXED", quantity="2")
        self.charge()
        bill = self.finalise(self.draft())
        self.credit(bill, quantities={bill.lines.get(code="TAXED").pk: D("1")})
        self.shift()
        self.pay(bill, 300, tenders=[*cash(100), {"method": "card", "amount": D("200"), "reference": "SLIP-1"}])
        day = timezone.localdate()
        taxes = {row["tax_name"]: (row["net"], row["tax"]) for row in selectors.tax_summary(self.facility, day, day)}
        self.assertEqual(taxes, {"": (D("1000"), 0), "VAT": (D("100"), D("13"))})
        self.assertEqual(selectors.revenue_by_head(self.facility, day, day), {"procedure": D("100"), "other": D("1000")})
        self.assertEqual({row["method"]: row["net"] for row in selectors.collections(self.facility, day, day)}, {"cash": D("100"), "card": D("200")})
        row = selectors.invoice_register(self.facility, day, day).get()
        self.assertEqual((row.total, row.credited, row.paid, row.balance), (D("1226"), D("113"), D("300"), D("813")))
        self.assertEqual(selectors.credit_note_register(self.facility, day, day).count(), 1)
        self.assertEqual(Receipt.objects.count(), 1)
