"""Who may do what, and that no other hospital can see or change any of it."""
from uuid import uuid4

from django.apps import apps
from django.db import connection
from django.test import TestCase

from apps.billing import cashier_urls, cashdesk, deposit_urls, invoices, pricing, urls
from apps.billing.base import BillingError
from apps.billing.models import CashierShift, CreditNote, DepositEntry, Invoice, Receipt, Refund, ServiceItem
from apps.billing.tests_base import BillingBase, D, cash
from apps.core.models import Facility
from apps.core.modules import ensure_facility_modules, set_module_enabled
from apps.core.tenants import onboard_tenant

TENDERS = {"tenders": [{"method": "cash", "amount": "1"}]}


class AccessTests(BillingBase, TestCase):
    def endpoints(self):
        """Module, method, path, a user who may call it, a user who may not."""
        x, desk, boss, books, nurse = uuid4(), self.cashier, self.admin, self.accountant, self.nurse
        account, invoice, service = f"accounts/{self.who.pk}/", f"invoices/{x}/", f"services/{x}/"
        billing = [
            ("get", "setup/", desk, nurse), ("put", "setup/", boss, desk), ("post", "taxes/", books, desk), ("post", f"taxes/{x}/retire/", boss, desk),
            ("post", "payers/", boss, desk), ("patch", f"payers/{x}/", boss, desk), ("get", "services/", desk, nurse),
            ("post", "services/", boss, desk), ("patch", service, boss, desk), ("get", service + "prices/", desk, nurse),
            ("post", service + "prices/", boss, desk), ("put", service + "package/", boss, desk), ("get", "unpriced/", desk, nurse),
            ("get", "accounts/", desk, nurse), ("get", account, desk, nurse), ("post", account + "charges/", desk, nurse),
            ("post", account + "drafts/", desk, nurse), ("post", f"charges/{x}/waive/", books, desk), ("get", "folios/", desk, nurse),
            ("get", "invoices/", desk, nurse), ("get", invoice, desk, nurse), ("patch", invoice, desk, nurse), ("delete", invoice, desk, nurse),
            ("post", invoice + "discount/", desk, nurse), ("post", invoice + "discount/decision/", books, desk),
            ("post", invoice + "finalise/", desk, nurse), ("post", invoice + "credit-notes/", books, desk), ("post", invoice + "credit/", books, desk),
            ("get", "approvals/", books, desk), ("post", f"refunds/{x}/decision/", books, desk)]
        cashier = [
            ("get", "my-shift/", desk, books), ("post", "my-shift/", desk, books), ("get", "shifts/", desk, nurse), ("get", f"shifts/{x}/", desk, nurse),
            ("post", f"shifts/{x}/close/", books, nurse), ("post", f"shifts/{x}/accept/", desk, nurse), ("post", invoice + "payments/", desk, books),
            ("post", invoice + "refunds/", desk, books), ("get", "refunds/", desk, nurse), ("post", f"refunds/{x}/pay/", desk, books),
            ("post", f"refunds/{x}/withdraw/", desk, books), ("get", f"receipts/{x}/", desk, nurse), ("get", "gateways/", desk, nurse)]
        patient = f"patients/{self.who.pk}/"
        deposits = [
            ("get", patient, desk, nurse), ("post", patient, desk, nurse), ("post", patient + "refunds/", desk, nurse),
            ("post", invoice + "apply/", desk, nurse), ("post", invoice + "keep/", desk, nurse)]
        return [(module, method, f"/api/v1/{module}/{path}", yes, no) for module, rows in
                (("billing", billing), ("cashier", cashier), ("deposits", deposits)) for method, path, yes, no in rows]

    def status(self, user, method, path):
        return getattr(self.client_for(user), method)(path, None if method == "get" else {}, format="json").status_code

    def test_every_endpoint_is_listed_and_needs_its_permission(self):
        rows = self.endpoints()
        views = [(route, method) for module in (urls, cashier_urls, deposit_urls) for route in module.urlpatterns
                 for method in ("get", "post", "put", "patch", "delete") if hasattr(route.callback.view_class, method)
                 and method in route.callback.view_class.http_method_names]
        self.assertEqual(len(rows), len(views))
        for _, method, path, allowed, denied in rows:
            with self.subTest(f"{method} {path}"):
                self.assertEqual(self.status(denied, method, path), 403)
                self.assertNotIn(self.status(allowed, method, path), (401, 403, 405, 500))

    def test_every_endpoint_is_closed_when_its_module_is_off(self):
        rows = self.endpoints()
        for module in ("deposits", "cashier", "billing"):
            set_module_enabled(self.facility, module, False)
        for _, method, path, allowed, _ in rows:
            with self.subTest(f"{method} {path}"):
                self.assertEqual(self.status(allowed, method, path), 403)

    def test_a_restricted_patient_is_not_shown(self):
        bill = self.invoice("500")
        self.who.is_restricted = True
        self.who.save(update_fields=["is_restricted"])
        self.assertEqual(self.api(self.cashier, "get", "billing/invoices/"), [])
        self.assertEqual(self.api(self.cashier, "get", "billing/accounts/"), [])
        self.api(self.cashier, "get", f"billing/accounts/{self.who.pk}/", expect=404)
        self.api(self.cashier, "get", f"billing/invoices/{bill.pk}/", expect=404)
        self.shift()
        self.api(self.cashier, "post", f"cashier/invoices/{bill.pk}/payments/", TENDERS, expect=404, key="some-key-1")


class IsolationTests(BillingBase, TestCase):
    def fill(self):
        """At least one row in every billing table."""
        scope = {"facility": self.facility}
        payer = pricing.save_payer(code="SYN", name="Synthetic payer", kind="corporate", user=self.admin, **scope)
        tax = pricing.add_tax(name="VAT", rate=D("13"), is_inclusive=False, user=self.admin, **scope)
        package = self.service("PACK", price="10", head="package", tax=tax)
        pricing.set_package(service_id=package.pk, items=[{"service_id": self.xray.pk, "quantity": D("1")}], user=self.admin, **scope)
        shift = self.shift(opening="1000")
        bill = self.invoice("500")
        self.pay(bill, 600, keep_excess=True)
        self.credit(bill)
        refund = cashdesk.request_refund(patient_id=self.who.pk, amount=D("50"), reason="x", user=self.cashier, **scope)
        cashdesk.pay_refund(refund_id=refund.pk, tenders=cash(50), key=str(uuid4()), user=self.cashier, **scope)
        cashdesk.close_shift(shift_id=shift.pk, counted_cash=D("1550"), handed_to_id=self.cashier2.pk, user=self.cashier, **scope)
        cashdesk.accept_handover(shift_id=shift.pk, counted_cash=D("1550"), user=self.cashier2, **scope)
        owed = self.invoice("300")
        invoices.approve_credit(invoice_id=owed.pk, amount=D("300"), reason="x", payer_id=payer.pk, user=self.admin, **scope)
        waiting = self.charge()
        return owed, shift, tax, payer, waiting

    def assert_isolated(self, facility):
        owed, shift, tax, payer, waiting = self.fill()
        boss, desk = self.staff("other-boss", "Hospital administrator", facility), self.staff("other-desk", "Cashier / billing", facility)
        books = self.staff("other-books", "Accounts manager", facility)
        self.assertEqual(self.api(desk, "get", "billing/setup/", facility=facility), {"settings": None, "taxes": [], "payers": []})
        for path in ("billing/services/", "billing/unpriced/", "billing/accounts/", "billing/folios/", "billing/invoices/", "cashier/shifts/",
                     "cashier/refunds/"):
            self.assertEqual(self.api(desk, "get", path, facility=facility), [], path)
        self.assertEqual(self.api(books, "get", "cashier/shifts/", facility=facility), [])
        self.assertEqual(self.api(books, "get", "billing/approvals/", facility=facility), {"discounts": [], "refunds": []})
        self.assertEqual(self.api(desk, "get", f"billing/accounts/?q={self.who.uhid}", facility=facility), [])
        receipt, refund = Receipt.objects.first(), Refund.objects.first()
        one, service = f"billing/invoices/{owed.pk}/", f"billing/services/{self.xray.pk}/"
        account, deposit = f"billing/accounts/{self.who.pk}/", f"deposits/patients/{self.who.pk}/"
        calls = [
            (desk, "get", one, None), (desk, "patch", one, {"version": 1}), (desk, "delete", one, None),
            (desk, "post", one + "discount/", {"version": 1, "kind": "", "value": "0"}), (books, "post", one + "discount/decision/", {"version": 1, "approve": True}),
            (desk, "post", one + "finalise/", {"version": 1}), (books, "post", one + "credit-notes/", {"reason": "x", "credited": "0"}),
            (books, "post", one + "credit/", {"reason": "x", "amount": "1"}), (books, "post", f"billing/refunds/{refund.pk}/decision/", {"approve": True}),
            (books, "post", f"billing/charges/{waiting.pk}/waive/", {"reason": "x"}), (boss, "post", f"billing/taxes/{tax.pk}/retire/", {}),
            (boss, "patch", f"billing/payers/{payer.pk}/", {"name": "x"}), (boss, "patch", service, {"name": "x"}), (desk, "get", service + "prices/", None),
            (boss, "post", service + "prices/", {"amount": "1"}), (boss, "put", service + "package/", {"items": []}),
            (desk, "get", account, None), (desk, "post", account + "charges/", {"service_id": str(self.xray.pk), "quantity": "1"}),
            (desk, "post", account + "drafts/", {}), (desk, "get", deposit, None), (desk, "post", deposit, TENDERS),
            (desk, "post", deposit + "refunds/", {"amount": "1", "reason": "x"}),
            (desk, "post", f"deposits/invoices/{owed.pk}/apply/", {"amount": "1"}), (desk, "post", f"deposits/invoices/{owed.pk}/keep/", {"amount": "1"}),
            (desk, "get", f"cashier/shifts/{shift.pk}/", None), (books, "get", f"cashier/shifts/{shift.pk}/", None),
            (books, "post", f"cashier/shifts/{shift.pk}/close/", {"counted_cash": "1"}), (books, "post", f"cashier/shifts/{shift.pk}/accept/", {"counted_cash": "1"}),
            (desk, "post", f"cashier/invoices/{owed.pk}/payments/", TENDERS), (desk, "post", f"cashier/invoices/{owed.pk}/refunds/", {"amount": "1", "reason": "x"}),
            (desk, "post", f"cashier/refunds/{refund.pk}/pay/", TENDERS), (desk, "post", f"cashier/refunds/{refund.pk}/withdraw/", {}),
            (desk, "get", f"cashier/receipts/{receipt.pk}/", None)]
        for user, method, path, body in calls:
            with self.subTest(f"{method} {path}"):
                self.api(user, method, path, body, expect=404, key="isolation-key", facility=facility)
        # Setup rows of another hospital are refused as parts of one's own.
        self.api(boss, "post", "billing/services/", {"code": "A", "name": "A", "head": "other", "tax_id": str(tax.pk)}, expect=400, facility=facility)
        self.assertEqual(self.client_for(self.cashier, facility).get("/api/v1/billing/invoices/").status_code, 403)

    def switch_on(self, facility):
        for module in ("ipd", "billing", "cashier", "deposits"):
            set_module_enabled(facility, module, True)

    def test_other_facility_of_the_same_group(self):
        facility = Facility.objects.create(code="E05", name="Branch", group_code="E05", tenant=self.tenant)
        ensure_facility_modules(facility)
        self.switch_on(facility)
        self.assert_isolated(facility)

    def test_other_hospital(self):
        _, facility = onboard_tenant(slug="b-2", name="Other", plan_code="enterprise", facility_code="B09", facility_name="Other")
        self.switch_on(facility)
        self.assert_isolated(facility)

    def test_each_facility_has_its_own_rules_and_numbers(self):
        facility = Facility.objects.create(code="E05", name="Branch", group_code="E05", tenant=self.tenant)
        ensure_facility_modules(facility)
        self.switch_on(facility)
        self.invoice("10")
        self.service("T10", price="10", facility=facility)
        invoices.add_charge(facility=facility, patient_id=self.who.pk, service_id=ServiceItem.objects.get(facility=facility).pk, quantity=D("1"),
                            key="some-key-1", user=self.admin)
        draft = invoices.create_draft(facility=facility, patient_id=self.who.pk, user=self.cashier)
        with self.assertRaisesRegex(BillingError, "Save the billing rules"):
            invoices.finalise(facility=facility, invoice_id=draft.pk, version=draft.version, user=self.cashier)
        self.settings(facility=facility)
        done = invoices.finalise(facility=facility, invoice_id=draft.pk, version=draft.version, user=self.cashier)
        self.assertEqual({row.number for row in Invoice.objects.all()}, {done.number})

    def test_every_table_hides_other_hospitals_in_the_database(self):
        self.fill()
        self.assertTrue(CreditNote.objects.exists() and DepositEntry.objects.exists() and CashierShift.objects.exists())
        tables = [model._meta.db_table for model in apps.get_app_config("billing").get_models()]
        self.assertEqual(len(tables), 17)
        other, _ = onboard_tenant(slug="b-3", name="Other", plan_code="enterprise", facility_code="B08", facility_name="Other")
        with connection.cursor() as cursor:
            cursor.execute("SELECT set_config('app.current_tenant_id', '', true)")
            cursor.execute(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'hms_rls_verify') "
                "THEN CREATE ROLE hms_rls_verify NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;")
            cursor.execute("GRANT USAGE ON SCHEMA public TO hms_rls_verify")
            for table in tables:
                cursor.execute(f"GRANT SELECT ON {table} TO hms_rls_verify")
            cursor.execute("SET LOCAL ROLE hms_rls_verify")
            for tenant, visible in ((self.tenant, True), (other, False)):
                cursor.execute("SELECT set_config('app.current_tenant_id', %s, true)", [str(tenant.pk)])
                for table in tables:
                    cursor.execute(f"SELECT count(*) FROM {table}")
                    self.assertEqual(cursor.fetchone()[0] > 0, visible, table)
            cursor.execute("RESET ROLE")
