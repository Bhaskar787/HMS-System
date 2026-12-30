from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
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

from .models import InventoryItem, StockBatch, StockLedger, Store, Vendor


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
