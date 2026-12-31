from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

from django.apps import apps
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connection, connections, transaction
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.billing import pricing
from apps.billing.tests_base import BillingBase, D
from apps.charges.services import capture_charge
from apps.claims import services as claims_services
from apps.core.errors import ModuleLockedError
from apps.core.models import Facility
from apps.core.modules import ensure_facility_modules, set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.emr.models import Encounter
from apps.finance import selectors, services, urls
from apps.finance.models import (
    Account,
    BankStatementLine,
    DoctorPayoutLine,
    DoctorPayoutStatement,
    FiscalPeriod,
    JournalEntry,
)
from apps.stores.models import InventoryItem, Store, Vendor
from apps.stores.services import receive_grn


class FinanceBase(BillingBase):
    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "finance", True)
        today = timezone.localdate()
        self.period = services.create_fiscal_period(
            facility=self.facility,
            name="Current Period",
            fiscal_year="2083-84",
            start_date=today - timedelta(days=30),
            end_date=today + timedelta(days=30),
            user=self.accountant,
        )
        self.cash_acc = services.save_account(
            facility=self.facility, code="1010", name="Cash & Bank", account_type="asset", user=self.accountant
        )
        self.ar_acc = services.save_account(
            facility=self.facility, code="1200", name="Accounts Receivable", account_type="asset", user=self.accountant
        )
        self.inv_acc = services.save_account(
            facility=self.facility, code="1300", name="Pharmacy & Store Inventory", account_type="asset", user=self.accountant
        )
        self.ap_acc = services.save_account(
            facility=self.facility, code="2010", name="Accounts Payable", account_type="liability", user=self.accountant
        )
        self.tds_acc = services.save_account(
            facility=self.facility, code="2020", name="TDS Payable", account_type="liability", user=self.accountant
        )
        self.doc_pay_acc = services.save_account(
            facility=self.facility, code="2030", name="Doctor Payable", account_type="liability", user=self.accountant
        )
        self.rev_acc = services.save_account(
            facility=self.facility, code="4010", name="Hospital Service Revenue", account_type="revenue", user=self.accountant
        )
        self.doc_exp_acc = services.save_account(
            facility=self.facility, code="5010", name="Doctor Share Expense", account_type="expense", user=self.accountant
        )


class FinanceTests(FinanceBase, TestCase):
    def endpoints(self):
        x = uuid4()
        return [
            ("get", "options/", self.accountant, self.nurse),
            ("get", "accounts/", self.accountant, self.nurse),
            ("post", "accounts/", self.accountant, self.nurse),
            ("patch", f"accounts/{x}/", self.accountant, self.nurse),
            ("get", "periods/", self.accountant, self.nurse),
            ("post", "periods/", self.accountant, self.nurse),
            ("post", f"periods/{x}/close/", self.accountant, self.nurse),
            ("get", "posting-rules/", self.accountant, self.nurse),
            ("post", "posting-rules/", self.accountant, self.nurse),
            ("get", "journals/", self.accountant, self.nurse),
            ("post", "journals/", self.accountant, self.nurse),
            ("post", f"journals/{x}/post/", self.accountant, self.nurse),
            ("post", f"journals/{x}/reverse/", self.accountant, self.nurse),
            ("post", "sync/", self.accountant, self.nurse),
            ("get", "bank-statements/", self.accountant, self.nurse),
            ("post", "bank-statements/", self.accountant, self.nurse),
            ("post", f"bank-statements/{x}/match/", self.accountant, self.nurse),
            ("get", "statements/trial-balance/", self.accountant, self.nurse),
            ("get", "statements/pnl/", self.accountant, self.nurse),
            ("get", "statements/balance-sheet/", self.accountant, self.nurse),
            ("get", "gl-export/", self.accountant, self.nurse),
            ("get", "doctor-share-rules/", self.accountant, self.nurse),
            ("post", "doctor-share-rules/", self.accountant, self.nurse),
            ("get", "doctor-payouts/", self.accountant, self.nurse),
            ("post", "doctor-payouts/", self.accountant, self.nurse),
            ("post", f"doctor-payouts/{x}/approve/", self.admin, self.nurse),
        ]

    def test_every_endpoint_permission_and_module_off(self):
        rows = self.endpoints()
        views = [
            (route, method)
            for route in urls.urlpatterns
            for method in ("get", "post", "put", "patch", "delete")
            if hasattr(route.callback.view_class, method)
            and method in route.callback.view_class.http_method_names
        ]
        self.assertEqual(len(rows), len(views))
        for method, path, allowed, denied in rows:
            with self.subTest(f"{method} {path}"):
                r_den = getattr(self.client_for(denied), method)(f"/api/v1/finance/{path}", {} if method != "get" else None, format="json")
                self.assertEqual(r_den.status_code, 403)
                r_ok = getattr(self.client_for(allowed), method)(f"/api/v1/finance/{path}", {} if method != "get" else None, format="json")
                self.assertNotIn(r_ok.status_code, (401, 403, 405, 500))

        self.api(self.accountant, "post", f"finance/periods/{self.period.pk}/close/")
        set_module_enabled(self.facility, "finance", False)
        for method, path, allowed, _ in rows:
            r_off = getattr(self.client_for(allowed), method)(f"/api/v1/finance/{path}", {} if method != "get" else None, format="json")
            self.assertEqual(r_off.status_code, 403)

    def test_journal_double_entry_immutability_reversal_and_statements(self):
        today = timezone.localdate().isoformat()
        # Unbalanced entry rejected
        self.api(
            self.accountant,
            "post",
            "finance/journals/",
            {
                "entry_date": today,
                "description": "Bad journal",
                "post_now": True,
                "lines": [
                    {"account_id": str(self.cash_acc.pk), "debit": "100.00", "credit": "0.00"},
                    {"account_id": str(self.rev_acc.pk), "debit": "0.00", "credit": "90.00"},
                ],
            },
            expect=400,
        )

        je = self.api(
            self.accountant,
            "post",
            "finance/journals/",
            {
                "entry_date": today,
                "description": "Direct cash revenue",
                "post_now": True,
                "lines": [
                    {"account_id": str(self.cash_acc.pk), "debit": "1000.00", "credit": "0.00"},
                    {"account_id": str(self.rev_acc.pk), "debit": "0.00", "credit": "1000.00"},
                ],
            },
            expect=201,
        )
        self.assertTrue(je["number"].startswith("JRN/"))

        # DB trigger protects posted journal
        with self.assertRaises(Exception):
            with transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute("UPDATE finance_journalentry SET description = 'tampered' WHERE id = %s", [je["id"]])

        tb = self.api(self.accountant, "get", "finance/statements/trial-balance/")
        self.assertTrue(tb["is_balanced"])
        self.assertEqual(tb["total_debit"], "1000.00")

        pnl = self.api(self.accountant, "get", "finance/statements/pnl/")
        self.assertEqual(pnl["total_revenue"], "1000.00")
        self.assertEqual(pnl["net_surplus"], "1000.00")

        bs = self.api(self.accountant, "get", "finance/statements/balance-sheet/")
        self.assertTrue(bs["is_balanced"])
        self.assertEqual(bs["total_assets"], "1000.00")
        self.assertEqual(bs["retained_earnings"], "1000.00")

        # Reverse journal
        rev = self.api(self.accountant, "post", f"finance/journals/{je['id']}/reverse/", {"reason": "Wrong entry"}, expect=201)
        self.assertEqual(str(rev["reversal_of_id"]), str(je["id"]))
        tb2 = self.api(self.accountant, "get", "finance/statements/trial-balance/")
        self.assertTrue(tb2["is_balanced"])
        self.assertEqual(tb2["total_debit"], "2000.00")
        pnl2 = self.api(self.accountant, "get", "finance/statements/pnl/")
        self.assertEqual(pnl2["net_surplus"], "0.00")

        # GL CSV export
        csv_resp = self.client_for(self.accountant).get("/api/v1/finance/gl-export/?format=csv")
        self.assertEqual(csv_resp.status_code, 200)
        self.assertIn(je["number"], csv_resp.content.decode())

    def test_auto_sync_from_billing_claims_stores_and_bank_reconciliation(self):
        today = timezone.localdate()
        # Posting rules
        for src, debit, credit in [
            ("billing_invoice", self.ar_acc, self.rev_acc),
            ("billing_credit_note", self.rev_acc, self.ar_acc),
            ("billing_receipt", self.cash_acc, self.ar_acc),
            ("claims_remittance", self.cash_acc, self.ar_acc),
            ("stores_grn", self.inv_acc, self.ap_acc),
        ]:
            self.api(
                self.accountant,
                "post",
                "finance/posting-rules/",
                {"source_type": src, "match_key": "*", "debit_account_id": str(debit.pk), "credit_account_id": str(credit.pk)},
                expect=201,
            )

        # Billing invoice + payment + credit note
        self.shift()
        inv = self.invoice("800")
        rct, _ = self.pay(inv, 500)
        self.credit(inv, reason="Partial credit", quantities={inv.lines.first().pk: D("0.5")})

        # Claims remittance
        set_module_enabled(self.facility, "claims", True)
        payer = pricing.save_payer(facility=self.facility, code="SSF", name="SSF", kind="government", user=self.admin)
        scheme = claims_services.save_scheme(
            facility=self.facility, payer_id=payer.pk, code="SSF-1", name="SSF Med", scheme_type="ssf", user=self.admin
        )
        pol = claims_services.enroll_policy(
            facility=self.facility, patient_id=self.who.pk, scheme_id=scheme.pk, policy_number="SSF-99", member_id="M99",
            valid_from=today - timedelta(days=5), valid_to=today + timedelta(days=100), user=self.admin
        )
        inv2 = self.invoice("600")
        clm = claims_services.create_claim(
            facility=self.facility, patient_id=self.who.pk, policy_id=pol.pk, invoice_ids=[inv2.pk], user=self.admin
        )
        claims_services.submit_claim(facility=self.facility, claim_id=clm.pk, user=self.admin)
        claims_services.adjudicate_claim(facility=self.facility, claim_id=clm.pk, decision="approved", user=self.admin)
        rem = claims_services.record_remittance(
            facility=self.facility, payer_id=payer.pk, reference_number="EFT-77", received_date=today,
            allocations=[{"claim_id": clm.pk, "invoice_id": inv2.pk, "settled_amount": D("600"), "tds_withheld": D("0")}],
            user=self.admin,
        )

        # Stores GRN
        set_module_enabled(self.facility, "stores", True)
        store = Store.objects.create(facility=self.facility, code="S1", name="Store 1")
        vendor = Vendor.objects.create(facility=self.facility, code="V1", name="Vendor 1")
        item = InventoryItem.objects.create(facility=self.facility, sku="SYR-1", name="Syringe", conversion_factor=D("1"))
        receive_grn(
            facility=self.facility, store=store, vendor=vendor, actor=self.admin,
            lines=[{"item_id": item.pk, "batch_no": "B1", "qty_received": "10", "unit_cost": "25", "mrp": "30"}],
        )

        sync1 = self.api(
            self.accountant,
            "post",
            "finance/sync/",
            {"date_from": today.isoformat(), "date_to": today.isoformat()},
        )
        self.assertGreaterEqual(sync1["posted_count"], 5)
        self.assertEqual(sync1["unmapped"], [])

        # Re-running sync is idempotent
        sync2 = self.api(
            self.accountant,
            "post",
            "finance/sync/",
            {"date_from": today.isoformat(), "date_to": today.isoformat()},
        )
        self.assertEqual(sync2["posted_count"], 0)
        self.assertEqual(sync2["skipped_existing"], sync1["posted_count"])

        # Bank reconciliation
        stmt = self.api(
            self.accountant,
            "post",
            "finance/bank-statements/",
            {
                "account_id": str(self.cash_acc.pk),
                "statement_date": today.isoformat(),
                "reference": "BANK-DEP-1",
                "amount": "500.00",
            },
            expect=201,
        )
        matched = self.api(
            self.accountant,
            "post",
            f"finance/bank-statements/{stmt['id']}/match/",
            {"receipt_id": str(rct.pk)},
        )
        self.assertEqual(matched["status"], "matched")
        stmt2 = self.api(
            self.accountant,
            "post",
            "finance/bank-statements/",
            {
                "account_id": str(self.cash_acc.pk),
                "statement_date": today.isoformat(),
                "reference": "BANK-EFT-77",
                "amount": "600.00",
            },
            expect=201,
        )
        matched2 = self.api(
            self.accountant,
            "post",
            f"finance/bank-statements/{stmt2['id']}/match/",
            {"remittance_id": str(rem.pk)},
        )
        self.assertEqual(matched2["status"], "matched")

    def test_doctor_revenue_share_tds_segregation_of_duties_and_module_blocker(self):
        today = timezone.localdate()
        self.api(
            self.accountant,
            "post",
            "finance/doctor-share-rules/",
            {
                "practitioner_id": self.doctor_profile.pk,
                "share_type": "percent",
                "share_value": "40.00",
                "tds_percent": "15.00",
                "effective_from": (today - timedelta(days=1)).isoformat(),
            },
            expect=201,
        )
        from apps.emr import services as emr_services
        enc = emr_services.open_direct_encounter(
            facility=self.facility,
            department=self.ward,
            patient=self.who,
            encounter_type=Encounter.Type.ER,
            practitioner=self.doctor_profile,
        )
        self.service("CONS", "OPD Consultation", price="1000", head="consultation")
        capture_charge(
            facility=self.facility,
            patient=self.who,
            source_module="emr",
            source_type="encounter",
            source_id=str(enc.pk),
            service_code="CONS",
            description="OPD Consultation",
            quantity="1",
        )
        self.finalise(self.draft())

        payout = self.api(
            self.accountant,
            "post",
            "finance/doctor-payouts/",
            {
                "practitioner_id": self.doctor_profile.pk,
                "period_start": today.isoformat(),
                "period_end": today.isoformat(),
            },
            expect=201,
        )
        # 40% of 1000 = 400; TDS 15% of 400 = 60; Net = 340
        self.assertEqual(payout["doctor_share"], "400.00")
        self.assertEqual(payout["tds_amount"], "60.00")
        self.assertEqual(payout["net_payable"], "340.00")

        # Segregation of duties: creator cannot approve
        self.api(
            self.accountant,
            "post",
            f"finance/doctor-payouts/{payout['id']}/approve/",
            {"post_to_gl": False},
            expect=400,
        )
        # Second person approves and posts to GL
        approved = self.api(
            self.admin,
            "post",
            f"finance/doctor-payouts/{payout['id']}/approve/",
            {
                "post_to_gl": True,
                "expense_account_id": str(self.doc_exp_acc.pk),
                "payable_account_id": str(self.doc_pay_acc.pk),
                "tds_account_id": str(self.tds_acc.pk),
            },
        )
        self.assertEqual(approved["status"], "posted")
        self.assertTrue(approved["journal_number"].startswith("JRN/"))

        # DB trigger protects approved payout
        with self.assertRaises(Exception):
            with transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute("DELETE FROM finance_doctorpayoutstatement WHERE id = %s", [payout["id"]])

        # Module blocker while period is open -> close period -> module can be turned off
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "finance", False)
        self.api(self.accountant, "post", f"finance/periods/{self.period.pk}/close/")
        set_module_enabled(self.facility, "finance", False)

    def test_cross_facility_and_tenant_isolation(self):
        other_fac = Facility.objects.create(tenant=self.tenant, code="FF2", group_code="F02", name="Finance Fac 2")
        ensure_facility_modules(other_fac)
        set_module_enabled(other_fac, "finance", True)
        other_acc = self.staff("acc-f2", "Accounts manager", other_fac)
        self.assertEqual(self.api(other_acc, "get", "finance/accounts/", facility=other_fac), [])

        t2, _ = onboard_tenant(slug="t2-fin", name="Tenant 2", facility_code="F03", facility_name="T2 Finance")
        with connection.cursor() as cur:
            cur.execute("SET LOCAL app.current_tenant_id = %s", [str(t2.pk)])
            self.assertEqual(Account.objects.count(), 0)
            self.assertEqual(FiscalPeriod.objects.count(), 0)
            self.assertEqual(JournalEntry.objects.count(), 0)
            self.assertEqual(BankStatementLine.objects.count(), 0)
        self.assertEqual(len(list(apps.get_app_config("finance").get_models())), 9)


class FinanceConcurrencyTests(FinanceBase, TransactionTestCase):
    def race(self, *functions):
        barrier = Barrier(len(functions), timeout=20)

        def run(fn):
            close_old_connections()
            try:
                barrier.wait()
                return fn()
            except (ValidationError, ModuleLockedError) as err:
                return err
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return [r for r in pool.map(run, functions) if not isinstance(r, Exception)]

    def test_concurrent_journal_posting_and_period_close(self):
        today = timezone.localdate()
        drafts = [
            services.create_journal_entry(
                facility=self.facility,
                entry_date=today,
                description=f"Concurrent JE {i}",
                lines=[
                    {"account_id": self.cash_acc.pk, "debit": D("100.00"), "credit": D("0.00")},
                    {"account_id": self.rev_acc.pk, "debit": D("0.00"), "credit": D("100.00")},
                ],
                post_now=False,
                user=self.accountant,
            )
            for i in range(3)
        ]
        done = self.race(*[
            lambda eid=d.pk: services.post_journal_entry(facility=self.facility, entry_id=eid, user=self.accountant)
            for d in drafts
            for _ in range(2)
        ])
        self.assertEqual(len(done), 3)
        nums = sorted(int(j.number[-5:]) for j in JournalEntry.objects.filter(status="posted"))
        self.assertEqual(nums, [1, 2, 3])

        # Race posting one new entry vs closing the period
        extra_draft = services.create_journal_entry(
            facility=self.facility,
            entry_date=today,
            description="Race with close",
            lines=[
                {"account_id": self.cash_acc.pk, "debit": D("50.00"), "credit": D("0.00")},
                {"account_id": self.rev_acc.pk, "debit": D("0.00"), "credit": D("50.00")},
            ],
            post_now=False,
            user=self.accountant,
        )
        res = self.race(
            lambda: services.post_journal_entry(facility=self.facility, entry_id=extra_draft.pk, user=self.accountant),
            lambda: services.close_fiscal_period(facility=self.facility, period_id=self.period.pk, user=self.accountant),
        )
        # Either post happened first (and close succeeded leaving zero drafts), or close ran while draft existed (refused) and post succeeded.
        self.assertGreaterEqual(len(res), 1)
        self.period.refresh_from_db()
        extra_draft.refresh_from_db()
        self.assertEqual(extra_draft.status, JournalEntry.Status.POSTED)
        if self.period.status != FiscalPeriod.Status.CLOSED:
            services.close_fiscal_period(facility=self.facility, period_id=self.period.pk, user=self.accountant)
            self.period.refresh_from_db()
        self.assertEqual(self.period.status, FiscalPeriod.Status.CLOSED)

    def test_concurrent_doctor_payout_never_double_pays_invoice_line(self):
        today = timezone.localdate()
        services.save_doctor_share_rule(
            facility=self.facility,
            practitioner_id=self.doctor_profile.pk,
            share_type="percent",
            share_value=D("30.00"),
            tds_percent=D("10.00"),
            effective_from=today - timedelta(days=1),
            user=self.accountant,
        )
        from apps.emr import services as emr_services
        enc = emr_services.open_direct_encounter(
            facility=self.facility,
            department=self.ward,
            patient=self.who,
            encounter_type=Encounter.Type.ER,
            practitioner=self.doctor_profile,
        )
        self.service("CONS-R", "OPD Consultation", price="500", head="consultation")
        capture_charge(
            facility=self.facility,
            patient=self.who,
            source_module="emr",
            source_type="encounter",
            source_id=str(enc.pk),
            service_code="CONS-R",
            description="OPD Consultation",
            quantity="1",
        )
        self.finalise(self.draft())

        done = self.race(*[
            lambda: services.generate_doctor_payout(
                facility=self.facility,
                practitioner_id=self.doctor_profile.pk,
                period_start=today,
                period_end=today,
                user=self.accountant,
            )
            for _ in range(4)
        ])
        self.assertEqual(len(done), 1)
        self.assertEqual(DoctorPayoutStatement.objects.count(), 1)
        self.assertEqual(DoctorPayoutLine.objects.count(), 1)
