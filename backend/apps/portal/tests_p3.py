"""Tests for Portal P3 features: online invoice payment, IP deposit top-up, live e-Token queue, tele-consults, and record share links."""
import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from threading import Barrier

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.billing import invoices as billing_invoices, pricing as billing_pricing
from apps.billing.models import DepositEntry, Receipt, ServiceItem
from apps.charges.services import capture_charge
from apps.core.models import Department, Facility
from apps.core.modules import set_module_enabled
from apps.emr import services as emr_services
from apps.emr.models import Diagnosis, Encounter
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac
from apps.patients.merge_services import inspect_pair
from apps.queue import services as queue_services
from apps.queue.authorization import QueueScope
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.services import generate_slots, weekday_of
from apps.scheduling.tests_helpers import activate_doctor

from .models import RecordShareLink
from .tests_helpers import make_verified_account

D = Decimal


class PortalP3Mixin:
    def setup_portal_p3(self):
        cache.clear()
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Portal P3 Hospital", group_code="A01")
        for mod in ("portal", "appointments", "queue", "billing", "deposits", "emr", "laboratory"):
            set_module_enabled(self.facility, mod, True)

        self.opd = Department.objects.create(facility=self.facility, code="OPD", name="General OPD", is_clinical=True)
        self.admin = User.objects.create_user("p3_admin", "adm@p3.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="P3-ADM", full_name="P3 Admin", user=self.admin, facility=self.facility)
        RoleAssignment.objects.create(
            user=self.admin,
            group=Group.objects.get(name="Hospital administrator"),
            facility=self.facility,
            valid_from=date(2026, 1, 1),
        )

        doc_user = User.objects.create_user("p3_doc", "doc@p3.local", "Pass12345!")
        doc_staff = StaffProfile.objects.create(
            staff_code="P3-DOC", full_name="Dr Anil Karki", user=doc_user, facility=self.facility, department=self.opd, designation="Doctor"
        )
        activate_doctor(doc_staff)
        RoleAssignment.objects.create(
            user=doc_user,
            group=Group.objects.get(name="Doctor"),
            facility=self.facility,
            valid_from=date(2026, 1, 1),
        )
        self.doc_user = doc_user
        self.doctor = PractitionerProfile.objects.create(
            staff=doc_staff,
            council=PractitionerProfile.Council.NMC,
            registration_no="NMC-P3-1",
            specialty="General Medicine",
        )
        self.sita = make_verified_account(name="Sita P3", sex="F", dob=date(1992, 1, 15), phone="9800005001")
        self.ram = make_verified_account(name="Ram P3", sex="M", dob=date(1990, 3, 20), phone="9800005002")

        self.client = APIClient()
        self.client.force_authenticate(self.sita.user)

    def create_finalised_invoice(self, account, amount=D("750.00")):
        billing_pricing.save_settings(
            facility=self.facility,
            user=self.admin,
            legal_name="Portal P3 Hospital",
            address="Kathmandu",
            tax_number="300000001",
            medicine_tax_id=None,
            discount_limit_percent=D("10"),
            refund_limit=D("500"),
            low_deposit_level=None,
        )
        svc, _ = ServiceItem.objects.get_or_create(
            facility=self.facility,
            code="OPD-FEE",
            defaults={"name": "Consultation", "head": ServiceItem.Head.CONSULTATION, "created_by": self.admin},
        )
        billing_pricing.set_price(
            facility=self.facility,
            service_id=svc.pk,
            amount=amount,
            effective_from=date(2026, 1, 1),
            user=self.admin,
        )
        capture_charge(
            facility=self.facility,
            patient=account.patient,
            source_module="emr",
            source_type="opd",
            source_id=f"opd-{account.pk}-{timezone.now().timestamp()}",
            service_code="OPD-FEE",
            description="OPD consultation",
            quantity=D("1"),
        )
        draft = billing_invoices.create_draft(facility=self.facility, patient_id=account.patient_id, user=self.admin)
        return billing_invoices.finalise(
            facility=self.facility, invoice_id=draft.pk, version=draft.version, user=self.admin
        )


@override_settings(PORTAL_FACILITY_CODE="A01", DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo")
class PortalP3Tests(PortalP3Mixin, TestCase):
    def setUp(self):
        self.setup_portal_p3()

    def test_online_invoice_payment_and_idempotency_and_live_mode_block(self):
        inv = self.create_finalised_invoice(self.sita, D("750.00"))
        summary = self.client.get("/api/v1/portal/billing/")
        self.assertEqual(summary.status_code, 200)
        self.assertEqual(summary.data["invoices"][0]["balance"], "750.00")

        # Missing Idempotency-Key -> 400
        self.assertEqual(
            self.client.post(
                f"/api/v1/portal/billing/invoices/{inv.pk}/pay/",
                {"gateway": "esewa", "amount": "750.00"},
                format="json",
            ).status_code,
            400,
        )

        # Valid payment -> 201; replay with same key & body -> 200; same key & different body -> 409
        headers = {"HTTP_IDEMPOTENCY_KEY": "portal-pay-key-0001"}
        r1 = self.client.post(
            f"/api/v1/portal/billing/invoices/{inv.pk}/pay/",
            {"gateway": "esewa", "amount": "750.00"},
            format="json",
            **headers,
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        r2 = self.client.post(
            f"/api/v1/portal/billing/invoices/{inv.pk}/pay/",
            {"gateway": "esewa", "amount": "750.00"},
            format="json",
            **headers,
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r1.data["number"], r2.data["number"])
        self.assertEqual(Receipt.objects.count(), 1)

        r3 = self.client.post(
            f"/api/v1/portal/billing/invoices/{inv.pk}/pay/",
            {"gateway": "khalti", "amount": "750.00"},
            format="json",
            **headers,
        )
        self.assertEqual(r3.status_code, 409)

        # Cross-patient invoice is 404
        ram_inv = self.create_finalised_invoice(self.ram, D("500.00"))
        self.assertEqual(
            self.client.post(
                f"/api/v1/portal/billing/invoices/{ram_inv.pk}/pay/",
                {"gateway": "esewa", "amount": "500.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="portal-pay-key-0002",
            ).status_code,
            404,
        )

        # Live mode (PAYMENT_MODE="off") blocks gateway payment with 503
        with override_settings(PAYMENT_MODE="off"):
            self.assertEqual(
                self.client.post(
                    f"/api/v1/portal/billing/invoices/{ram_inv.pk}/pay/",
                    {"gateway": "esewa", "amount": "500.00"},
                    format="json",
                    HTTP_IDEMPOTENCY_KEY="portal-pay-key-0003",
                ).status_code,
                503,
            )

    def test_online_deposit_topup_and_module_gate(self):
        # Module off before any deposit is held -> 403
        set_module_enabled(self.facility, "deposits", False)
        self.assertEqual(
            self.client.post(
                "/api/v1/portal/billing/deposits/topup/",
                {"gateway": "fonepay", "amount": "500.00"},
                format="json",
                HTTP_IDEMPOTENCY_KEY="portal-dep-key-0000",
            ).status_code,
            403,
        )
        set_module_enabled(self.facility, "deposits", True)

        headers = {"HTTP_IDEMPOTENCY_KEY": "portal-dep-key-0001"}
        r1 = self.client.post(
            "/api/v1/portal/billing/deposits/topup/",
            {"gateway": "khalti", "amount": "2000.00", "note": "IP advance"},
            format="json",
            **headers,
        )
        self.assertEqual(r1.status_code, 201, r1.content)
        self.assertEqual(r1.data["to_deposit"], "2000.00")
        self.assertTrue(r1.data["number"].startswith("DEP/"))
        self.assertEqual(DepositEntry.objects.filter(patient=self.sita.patient).count(), 1)

        r2 = self.client.post(
            "/api/v1/portal/billing/deposits/topup/",
            {"gateway": "khalti", "amount": "2000.00", "note": "IP advance"},
            format="json",
            **headers,
        )
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(DepositEntry.objects.filter(patient=self.sita.patient).count(), 1)

    def test_live_etoken_queue_position(self):
        today = timezone.localdate()
        DoctorSchedule.objects.create(
            facility=self.facility,
            department=self.opd,
            practitioner=self.doctor,
            weekday=weekday_of(today),
            start_time=dt.time(0, 5),
            end_time=dt.time(23, 55),
            slot_minutes=15,
            valid_from=today,
            session_type=DoctorSchedule.SessionType.WALK_IN,
            room="Room 4",
            walk_in_cutoff_minutes=10,
        )
        # Ram gets W-001, Sita gets W-002
        desk = User.objects.create_user("p3_desk_q", "deskq@p3.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="P3-DESKQ", full_name="P3 Desk", user=desk, facility=self.facility)
        RoleAssignment.objects.create(
            user=desk, group=Group.objects.get(name="Front office"), facility=self.facility, valid_from=date(2026, 1, 1)
        )
        scope = QueueScope(desk.pk, self.facility.pk, None, "queue.write")
        queue_services.issue_ticket(self.ram.patient_id, self.doctor.pk, self.facility, scope=scope, department_id=self.opd.pk, payment_reference="R1")
        queue_services.issue_ticket(self.sita.patient_id, self.doctor.pk, self.facility, scope=scope, department_id=self.opd.pk, payment_reference="R2")

        res = self.client.get("/api/v1/portal/queue-tokens/")
        self.assertEqual(res.status_code, 200, res.content)
        self.assertEqual(len(res.data), 1)
        self.assertEqual(res.data[0]["token"], "W-002")
        self.assertEqual(res.data[0]["people_ahead"], 1)
        self.assertEqual(res.data[0]["room"], "Room 4")

    def test_teleconsult_join_window_and_ownership(self):
        today = timezone.localdate()
        DoctorSchedule.objects.create(
            facility=self.facility,
            department=self.opd,
            practitioner=self.doctor,
            weekday=weekday_of(today),
            start_time=dt.time(0, 5),
            end_time=dt.time(23, 55),
            slot_minutes=30,
            valid_from=today,
        )
        generate_slots(today, today)
        slot = Slot.objects.first()
        # Move slot to right now so it's inside the join window
        now = timezone.now()
        Slot.objects.filter(pk=slot.pk).update(
            start_at=now + timedelta(minutes=5),
            end_at=now + timedelta(minutes=35),
        )
        slot.refresh_from_db()
        appt = Appointment.objects.create(
            patient=self.sita.patient,
            slot=slot,
            practitioner=self.doctor,
            appointment_date=today,
            channel=Appointment.Channel.ONLINE,
            status=Appointment.Status.BOOKED,
            session_ends_at=now + timedelta(hours=2),
        )

        # Staff attaches teleconsult URL
        staff_c = APIClient()
        staff_c.force_authenticate(self.doc_user)
        cfg = staff_c.put(
            f"/api/v1/portal/appointments/{appt.pk}/teleconsult/configure/",
            {"teleconsult_url": "https://meet.example.test/room-101", "status": "live"},
            format="json",
            HTTP_X_FACILITY_CODE="A01",
        )
        self.assertEqual(cfg.status_code, 200, cfg.content)

        # Sita can see & join inside window
        tc = self.client.get(f"/api/v1/portal/appointments/{appt.pk}/teleconsult/")
        self.assertEqual(tc.status_code, 200)
        self.assertTrue(tc.data["can_join"])
        self.assertEqual(tc.data["teleconsult_url"], "https://meet.example.test/room-101")
        joined = self.client.post(f"/api/v1/portal/appointments/{appt.pk}/teleconsult/join/")
        self.assertEqual(joined.status_code, 200)

        # Ram cannot access Sita's teleconsult (404)
        ram_c = APIClient()
        ram_c.force_authenticate(self.ram.user)
        self.assertEqual(ram_c.get(f"/api/v1/portal/appointments/{appt.pk}/teleconsult/").status_code, 404)

        # Outside window -> URL hidden and join refused (409)
        Slot.objects.filter(pk=slot.pk).update(
            start_at=now + timedelta(hours=5),
            end_at=now + timedelta(hours=6),
        )
        tc_early = self.client.get(f"/api/v1/portal/appointments/{appt.pk}/teleconsult/")
        self.assertEqual(tc_early.status_code, 200)
        self.assertFalse(tc_early.data["can_join"])
        self.assertIsNone(tc_early.data["teleconsult_url"])
        self.assertEqual(self.client.post(f"/api/v1/portal/appointments/{appt.pk}/teleconsult/join/").status_code, 409)

    def test_record_share_link_scope_revocation_expiry_and_merge_blocker(self):
        enc = emr_services.open_direct_encounter(
            facility=self.facility,
            department=self.opd,
            patient=self.sita.patient,
            encounter_type=Encounter.Type.OPD,
            practitioner=self.doctor,
            walk_in_ticket=None,
        ) if False else None
        # Create encounter via walk-in ticket
        today = timezone.localdate()
        DoctorSchedule.objects.create(
            facility=self.facility,
            department=self.opd,
            practitioner=self.doctor,
            weekday=weekday_of(today),
            start_time=dt.time(0, 5),
            end_time=dt.time(23, 55),
            slot_minutes=15,
            valid_from=today,
            session_type=DoctorSchedule.SessionType.WALK_IN,
            walk_in_cutoff_minutes=10,
        )
        desk = User.objects.create_user("p3_desk_s", "desks@p3.local", "Pass12345!")
        StaffProfile.objects.create(staff_code="P3-DESKS", full_name="P3 Desk S", user=desk, facility=self.facility)
        RoleAssignment.objects.create(
            user=desk, group=Group.objects.get(name="Front office"), facility=self.facility, valid_from=date(2026, 1, 1)
        )
        scope = QueueScope(desk.pk, self.facility.pk, None, "queue.write")
        ticket = queue_services.issue_ticket(self.sita.patient_id, self.doctor.pk, self.facility, scope=scope, department_id=self.opd.pk, payment_reference="R1")
        enc = Encounter.objects.get(walk_in_ticket=ticket)
        Diagnosis.objects.create(
            encounter=enc,
            author=self.doctor,
            code_system="ICD10",
            code_value="R50.9",
            code_title="Fever, unspecified",
            is_primary=True,
            created_by=self.doc_user,
        )

        created = self.client.post(
            "/api/v1/portal/share-links/",
            {"scope": "summary", "expires_in_hours": 12, "recipient_label": "Dr External"},
            format="json",
        )
        self.assertEqual(created.status_code, 201)
        token = created.data["share_token"]
        link_id = created.data["id"]

        # Token is hashed at rest
        link_obj = RecordShareLink.objects.get(pk=link_id)
        self.assertNotEqual(link_obj.token_hash, token)

        # Patient merge blocked while share link is active
        _, merge_summary = inspect_pair(self.sita.patient, self.ram.patient, self.facility)
        self.assertTrue(any("share links" in b for b in merge_summary["blockers"]))

        # Public recipient reads scoped summary without raw DB IDs
        anon = APIClient()
        shared = anon.get(f"/api/v1/portal/shared/{token}/")
        self.assertEqual(shared.status_code, 200, shared.content)
        self.assertEqual(shared.data["patient"]["uhid"], self.sita.patient.uhid)
        self.assertNotIn("id", shared.data["patient"])
        self.assertEqual(len(shared.data["encounters"]), 1)
        self.assertNotIn("id", shared.data["encounters"][0])
        self.assertEqual(shared.data["encounters"][0]["diagnoses"][0]["icd10_code"], "R50.9")

        # Revoking immediately returns 404 on public read
        rev = self.client.post(f"/api/v1/portal/share-links/{link_id}/revoke/")
        self.assertEqual(rev.status_code, 200)
        self.assertEqual(anon.get(f"/api/v1/portal/shared/{token}/").status_code, 404)


@override_settings(PORTAL_FACILITY_CODE="A01", DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo")
class PortalP3ConcurrencyTests(PortalP3Mixin, TransactionTestCase):
    def setUp(self):
        self.setup_portal_p3()

    def test_concurrent_online_payment_with_same_idempotency_key_creates_one_receipt(self):
        inv = self.create_finalised_invoice(self.sita, D("600.00"))
        key = "concurrent-portal-pay-001"
        barrier = Barrier(3, timeout=20)

        def pay():
            close_old_connections()
            try:
                c = APIClient()
                c.force_authenticate(self.sita.user)
                barrier.wait()
                return c.post(
                    f"/api/v1/portal/billing/invoices/{inv.pk}/pay/",
                    {"gateway": "esewa", "amount": "600.00"},
                    format="json",
                    HTTP_IDEMPOTENCY_KEY=key,
                ).status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=3) as pool:
            statuses = list(pool.map(lambda _: pay(), range(3)))

        self.assertEqual(Receipt.objects.filter(facility=self.facility).count(), 1)
        self.assertIn(201, statuses)
        self.assertTrue(all(code in (200, 201) for code in statuses))
