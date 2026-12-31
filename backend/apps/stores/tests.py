from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.errors import AppendOnlyError
from apps.core.models import Facility
from apps.core.modules import set_module_enabled
from apps.core.tenant_context import tenant_context
from apps.core.tenants import onboard_tenant
from apps.identity.models import RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac

from .models import GoodsReceiptNote, InventoryItem, StockBatch, StockLedger, Store, Vendor
from .services import approve_purchase_order, create_purchase_order, receive_grn


class StoresProcurementAndLedgerTests(TestCase):
    def setUp(self):
        sync_rbac()
        self.tenant, self.facility = onboard_tenant(
            slug="stores-hosp",
            name="Stores Hospital",
            plan_code="enterprise",
            facility_code="S01",
            facility_name="Main Campus",
        )
        self.storekeeper = User.objects.create_user("sk_user", "sk@s.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="SK-1", full_name="Store Keeper", user=self.storekeeper, facility=self.facility)
        RoleAssignment.objects.create(
            user=self.storekeeper,
            group=Group.objects.get(name="Storekeeper / purchase"),
            facility=self.facility,
            valid_from=date(2026, 1, 1),
        )
        self.approver = User.objects.create_user("ha_user", "ha@s.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="HA-1", full_name="Hospital Admin", user=self.approver, facility=self.facility)
        RoleAssignment.objects.create(
            user=self.approver,
            group=Group.objects.get(name="Hospital administrator"),
            facility=self.facility,
            valid_from=date(2026, 1, 1),
        )
        self.central = Store.objects.create(facility=self.facility, code="CEN", name="Central Store", kind="central")
        self.pharmacy = Store.objects.create(facility=self.facility, code="PHM", name="OP Pharmacy", kind="pharmacy")
        self.vendor = Vendor.objects.create(facility=self.facility, code="VND-1", name="Nepal Med Supplies")
        self.item = InventoryItem.objects.create(
            facility=self.facility,
            sku="PCM-500",
            name="Paracetamol 500mg",
            category="drug",
            purchase_unit="Box",
            issue_unit="Tab",
            conversion_factor=Decimal("10.00"),
            reorder_level=Decimal("15.00"),
        )

    def test_po_sod_grn_fefo_indent_and_immutable_ledger(self):
        sk_client = APIClient()
        sk_client.force_authenticate(user=self.storekeeper)
        ha_client = APIClient()
        ha_client.force_authenticate(user=self.approver)
        headers = {"HTTP_X_TENANT_SLUG": "stores-hosp", "HTTP_X_FACILITY_CODE": "S01"}

        # 1. Create PO as Storekeeper -> PO/YYYY-YY/00001
        po_resp = sk_client.post(
            "/api/v1/stores/purchase-orders/",
            {
                "store_id": str(self.central.id),
                "vendor_id": str(self.vendor.id),
                "lines": [{"item_id": str(self.item.id), "qty_ordered": "5", "unit_cost": "100.00"}],
            },
            format="json",
            **headers,
        )
        self.assertEqual(po_resp.status_code, 201, po_resp.content)
        po_id = po_resp.data["id"]
        self.assertTrue(po_resp.data["po_number"].startswith("PO/"))

        # Storekeeper lacks stores.approve -> 403
        self.assertEqual(
            sk_client.post(f"/api/v1/stores/purchase-orders/{po_id}/approve/", **headers).status_code,
            403,
        )
        # Hospital Admin approves -> 200
        self.assertEqual(
            ha_client.post(f"/api/v1/stores/purchase-orders/{po_id}/approve/", **headers).status_code,
            200,
        )

        # 2. Receive 2 batches via GRN (B-EARLY expires in 30 days, B-LATE in 200 days, B-EXP expired yesterday)
        today = timezone.localdate()
        grn1 = sk_client.post(
            "/api/v1/stores/grns/",
            {
                "store_id": str(self.central.id),
                "vendor_id": str(self.vendor.id),
                "purchase_order_id": po_id,
                "invoice_no": "INV-881",
                "lines": [
                    {
                        "item_id": str(self.item.id),
                        "batch_no": "B-LATE",
                        "qty_received": "2",
                        "unit_cost": "10.00",
                        "mrp": "15.00",
                        "expiry_date": (today + timedelta(days=200)).isoformat(),
                    },
                    {
                        "item_id": str(self.item.id),
                        "batch_no": "B-EARLY",
                        "qty_received": "1",
                        "unit_cost": "10.00",
                        "mrp": "15.00",
                        "expiry_date": (today + timedelta(days=30)).isoformat(),
                    },
                    {
                        "item_id": str(self.item.id),
                        "batch_no": "B-EXPIRED",
                        "qty_received": "1",
                        "unit_cost": "10.00",
                        "mrp": "15.00",
                        "expiry_date": (today - timedelta(days=1)).isoformat(),
                    },
                ],
            },
            format="json",
            **headers,
        )
        self.assertEqual(grn1.status_code, 201, grn1.content)

        # Stock check excludes expired batch by default: B-EARLY (10) + B-LATE (20) = 30
        stock_resp = sk_client.get("/api/v1/stores/stock/", **headers)
        self.assertEqual(stock_resp.status_code, 200)
        self.assertEqual([b["batch_no"] for b in stock_resp.data["balances"]], ["B-EARLY", "B-LATE"])
        self.assertEqual(len(stock_resp.data["near_expiry"]), 2)  # B-EXPIRED + B-EARLY

        # 3. Create indent from Central -> Pharmacy for 14 units -> FEFO pulls 10 from B-EARLY + 4 from B-LATE!
        ind_resp = sk_client.post(
            "/api/v1/stores/indents/",
            {
                "from_store_id": str(self.central.id),
                "to_store_id": str(self.pharmacy.id),
                "lines": [{"item_id": str(self.item.id), "qty_requested": "14"}],
            },
            format="json",
            **headers,
        )
        self.assertEqual(ind_resp.status_code, 201, ind_resp.content)
        ind_id = ind_resp.data["id"]

        issue_resp = ha_client.post(f"/api/v1/stores/indents/{ind_id}/issue/", **headers)
        self.assertEqual(issue_resp.status_code, 200, issue_resp.content)

        pharm_stock = sk_client.get(f"/api/v1/stores/stock/?store_id={self.pharmacy.id}", **headers).data["balances"]
        self.assertEqual(
            [(r["batch_no"], r["qty_on_hand"]) for r in pharm_stock],
            [("B-EARLY", "10.00"), ("B-LATE", "4.00")],
        )

        # 4. Recall trace on B-EARLY tracks GRN -> transfer_out -> transfer_in
        recall = sk_client.get("/api/v1/stores/ledger/?batch_no=B-EARLY", **headers)
        self.assertEqual([e["movement_type"] for e in recall.data], ["grn", "transfer_out", "transfer_in"])

        # 5. Ledger immutability & tenant isolation
        with self.assertRaises(AppendOnlyError):
            StockLedger.objects.filter(facility=self.facility).update(qty_delta=Decimal("99"))
        with self.assertRaises(AppendOnlyError):
            StockLedger.objects.first().delete()

        other_tenant, _ = onboard_tenant(
            slug="other-stores", name="Other", plan_code="enterprise", facility_code="O01", facility_name="O01"
        )
        with tenant_context(other_tenant):
            self.assertEqual(Store.objects.count(), 0)
            self.assertEqual(StockLedger.objects.count(), 0)

        # 6. Disabled stores module blocks API
        set_module_enabled(self.facility, "stores", False)
        self.assertEqual(sk_client.get("/api/v1/stores/stock/", **headers).status_code, 403)


class ReceivingTests(TestCase):
    """GRN rules that decide what a pharmacy can dispense and at what price."""

    def setUp(self):
        self.tenant, self.facility = onboard_tenant(slug="grn-a", name="A", plan_code="enterprise", facility_code="G01", facility_name="A")
        self.setup_store(self.facility)

    def setup_store(self, facility):
        self.store = Store.objects.create(facility=facility, code="CEN", name="Central", kind="central")
        self.vendor = Vendor.objects.create(facility=facility, code="V", name="Vendor")
        self.item = InventoryItem.objects.create(facility=facility, sku="TAB", name="Demo tablet", category="drug",
                                                 issue_unit="Tab", conversion_factor=Decimal("15"))

    def receive(self, facility=None, **changes):
        line = {"item_id": str(self.item.pk), "batch_no": "B1", "qty_received": "2", "unit_cost": "15.00", "mrp": "20.00",
                "expiry_date": "2030-01-31", **changes}
        extra = {key: line.pop(key) for key in ("purchase_order_id", "qc_passed") if key in line}
        return receive_grn(facility=facility or self.facility, store=self.store, vendor=self.vendor, lines=[line], actor=None, **extra)

    def test_box_price_becomes_a_tablet_price_rounded_down(self):
        grn = self.receive()
        batch, entry = StockBatch.objects.get(), StockLedger.objects.get()
        self.assertEqual((batch.mrp, batch.unit_cost), (Decimal("1.33"), Decimal("1.00")))
        self.assertEqual((entry.qty_delta, entry.unit_cost), (Decimal("30"), Decimal("1.00")))
        self.assertLessEqual(batch.mrp * 15, Decimal("20.00"))
        self.assertEqual(grn.lines.get().mrp, Decimal("20.00"))     # as printed on the box

    def test_receiving_a_known_batch_never_rewrites_its_price_or_expiry(self):
        self.receive()
        for change in ({"mrp": "30.00"}, {"expiry_date": "2031-01-31"}, {"expiry_date": None}):
            with self.assertRaisesMessage(ValidationError, "needs its own batch number"):
                self.receive(**change)
        self.receive(unit_cost="14.00")                             # a new purchase rate is normal
        batch = StockBatch.objects.get()
        self.assertEqual((batch.mrp, batch.unit_cost, batch.expiry_date), (Decimal("1.33"), Decimal("1.00"), date(2030, 1, 31)))
        self.assertEqual(sum(StockLedger.objects.values_list("qty_delta", flat=True)), 60)

    def test_a_failed_quality_check_sent_as_text_adds_no_stock(self):
        sync_rbac()
        keeper = User.objects.create_user("keeper", "k@s.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="K-1", full_name="Keeper", user=keeper, facility=self.facility)
        RoleAssignment.objects.create(user=keeper, group=Group.objects.get(name="Storekeeper / purchase"),
                                      facility=self.facility, valid_from=timezone.localdate())
        client = APIClient()
        client.force_authenticate(keeper)
        client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        body = {"store_id": str(self.store.pk), "vendor_id": str(self.vendor.pk), "qc_passed": "false", "lines": [
            {"item_id": str(self.item.pk), "batch_no": "QC1", "qty_received": "1", "unit_cost": "1", "mrp": "2"}]}
        response = client.post("/api/v1/stores/grns/", body, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertFalse(GoodsReceiptNote.objects.get().qc_passed)
        self.assertFalse(StockLedger.objects.exists())
        self.assertEqual(client.post("/api/v1/stores/grns/", {**body, "qc_passed": "maybe"}, format="json").status_code, 400)

    def test_part_delivery_keeps_the_order_open(self):
        po = create_purchase_order(facility=self.facility, store=self.store, vendor=self.vendor, actor=None,
                                   lines=[{"item_id": self.item.pk, "qty_ordered": "5", "unit_cost": "15"}])
        approve_purchase_order(facility=self.facility, po_id=po.pk, actor=None)
        self.receive(purchase_order_id=po.pk)
        po.refresh_from_db()
        self.assertEqual(po.status, "approved")
        self.receive(purchase_order_id=po.pk, qty_received="3", qc_passed=False)    # rejected goods do not count
        po.refresh_from_db()
        self.assertEqual(po.status, "approved")
        self.receive(purchase_order_id=po.pk, qty_received="3")
        po.refresh_from_db()
        self.assertEqual((po.status, po.lines.get().qty_received), ("received", 5))

    def test_two_hospitals_can_use_the_same_document_number(self):
        first = self.receive()
        _, other = onboard_tenant(slug="grn-b", name="B", plan_code="enterprise", facility_code="G02", facility_name="B")
        self.setup_store(other)
        self.assertEqual(self.receive(facility=other).grn_number, first.grn_number)

    def test_bad_numbers_and_dates_are_refused(self):
        for change in ({"mrp": "abc"}, {"qty_received": "NaN"}, {"expiry_date": "31/01/2030"}):
            with self.assertRaises(ValidationError):
                self.receive(**change)

    def test_migration_recalculates_batches_received_with_box_prices(self):
        from importlib import import_module

        from django.apps import apps
        migration = import_module("apps.stores.migrations.0004_batch_price_per_issue_unit")
        self.receive()
        StockBatch.objects.update(mrp=Decimal("20.00"), unit_cost=Decimal("15.00"))
        for _ in range(2):                                          # safe to run again
            migration.to_issue_unit(apps, None)
            batch = StockBatch.objects.get()
            self.assertEqual((batch.mrp, batch.unit_cost), (Decimal("1.33"), Decimal("1.00")))

    def test_received_batch_correction_requires_second_supervisor_approval_and_audits(self):
        sync_rbac()
        keeper = User.objects.create_user("keeper-corr", "kc@s.local", "Pass12345!")
        supervisor = User.objects.create_user("sup-corr", "sc@s.local", "Pass12345!")
        for code, u, role in (
            ("KC1", keeper, "Storekeeper / purchase"),
            ("SC1", supervisor, "Hospital administrator"),
        ):
            StaffProfile.objects.create(staff_code=code, full_name=code, user=u, facility=self.facility)
            RoleAssignment.objects.create(
                user=u, group=Group.objects.get(name=role), facility=self.facility, valid_from=timezone.localdate()
            )
        self.receive()
        batch = StockBatch.objects.get()

        c_keeper = APIClient()
        c_keeper.force_authenticate(keeper)
        c_keeper.credentials(HTTP_X_FACILITY_CODE=self.facility.code)

        c_sup = APIClient()
        c_sup.force_authenticate(supervisor)
        c_sup.credentials(HTTP_X_FACILITY_CODE=self.facility.code)

        # Requesting with no actual changes fails
        same_req = c_keeper.post(
            "/api/v1/stores/batch-corrections/",
            {"batch_id": str(batch.pk), "expiry_date": "2030-01-31", "unit_cost": "1.00", "mrp": "1.33", "reason": "No op"},
            format="json",
        )
        self.assertEqual(same_req.status_code, 400)

        # Valid correction request succeeds
        req_res = c_keeper.post(
            "/api/v1/stores/batch-corrections/",
            {"batch_id": str(batch.pk), "expiry_date": "2031-06-30", "unit_cost": "1.20", "mrp": "1.50", "reason": "Misread box sticker expiry and rate"},
            format="json",
        )
        self.assertEqual(req_res.status_code, 201, req_res.content)
        cid = req_res.data["id"]

        # Batch values stay unchanged until supervisor approves
        batch.refresh_from_db()
        self.assertEqual((batch.expiry_date, batch.unit_cost, batch.mrp), (date(2030, 1, 31), Decimal("1.00"), Decimal("1.33")))

        # Requester cannot self-approve even if another supervisor role; storekeeper lacks stores.approve anyway
        self.assertEqual(
            c_keeper.post(f"/api/v1/stores/batch-corrections/{cid}/decide/", {"approve": True}, format="json").status_code,
            403,
        )
        # Supervisor cannot decide without reason on rejection
        self.assertEqual(
            c_sup.post(f"/api/v1/stores/batch-corrections/{cid}/decide/", {"approve": False}, format="json").status_code,
            400,
        )
        # Approval by second supervisor updates the batch and records old/new audit trail
        ok_res = c_sup.post(
            f"/api/v1/stores/batch-corrections/{cid}/decide/",
            {"approve": True, "decision_note": "Verified against vendor invoice"},
            format="json",
        )
        self.assertEqual(ok_res.status_code, 200, ok_res.content)
        self.assertEqual(ok_res.data["status"], "approved")
        self.assertEqual(ok_res.data["old_unit_cost"], "1.00")
        self.assertEqual(ok_res.data["new_unit_cost"], "1.20")
        batch.refresh_from_db()
        self.assertEqual((batch.expiry_date, batch.unit_cost, batch.mrp), (date(2031, 6, 30), Decimal("1.20"), Decimal("1.50")))

        # Same user who submitted cannot approve their own request even if they hold both roles
        RoleAssignment.objects.create(
            user=supervisor,
            group=Group.objects.get(name="Storekeeper / purchase"),
            facility=self.facility,
            valid_from=timezone.localdate(),
        )
        req2 = c_sup.post(
            "/api/v1/stores/batch-corrections/",
            {"batch_id": str(batch.pk), "mrp": "1.60", "reason": "MRP update"},
            format="json",
        )
        self.assertEqual(req2.status_code, 201)
        self_approve = c_sup.post(
            f"/api/v1/stores/batch-corrections/{req2.data['id']}/decide/",
            {"approve": True},
            format="json",
        )
        self.assertEqual(self_approve.status_code, 400)
        self.assertIn("another supervisor", self_approve.data["detail"].lower())
