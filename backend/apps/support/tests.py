"""Tests for all 7 P3 support modules, IPD vacated hook, merge blockers, module blockers, RBAC, and RLS."""
from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.charges.models import PendingCharge
from apps.core.errors import AppendOnlyError, ModuleLockedError
from apps.core.models import Department, Facility
from apps.core.modules import set_module_enabled
from apps.core.tenant_context import tenant_context
from apps.core.tenants import onboard_tenant
from apps.emr import services as emr_services
from apps.emr.models import Encounter
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac
from apps.ipd import services as ipd_services
from apps.ipd.models import Admission, Bed, BedClass, Room, Ward
from apps.ot.models import Operation, Procedure, Theatre, TheatreChargeRule
from apps.patients.merge_services import inspect_pair
from apps.patients.services import register_patient
from apps.scheduling.tests_helpers import activate_doctor

from .models import (
    AmbulanceTrip,
    AmbulanceVehicle,
    BirthRegister,
    BreakdownTicket,
    CleaningTask,
    CodingReview,
    DeathRegister,
    DietOrder,
    DietType,
    EquipmentAsset,
    FeedbackEntry,
    InstrumentTray,
    LaundryBatch,
    MaintenanceSchedule,
    RecordFolder,
    SterilisationCycle,
    SteriliserMachine,
    TrayIssue,
)

SUPPORT_MODULES = ("cssd", "dietary", "housekeeping", "ambulance", "biomedical", "mrd", "feedback")


class SupportTestMixin:
    def setup_hospital(self):
        sync_rbac()
        self.tenant, self.facility = onboard_tenant(
            slug="sup-hosp",
            name="Support Hospital",
            plan_code="enterprise",
            facility_code="H01",
            facility_name="Main Wing",
        )
        for mod in ("ipd", "ot", "emr", *SUPPORT_MODULES):
            set_module_enabled(self.facility, mod, True)

        self.other_tenant, self.other_facility = onboard_tenant(
            slug="other-sup",
            name="Other Hospital",
            plan_code="enterprise",
            facility_code="H99",
            facility_name="Other Wing",
        )
        for mod in SUPPORT_MODULES:
            set_module_enabled(self.other_facility, mod, True)

        self.dept = Department.objects.create(facility=self.facility, code="MED", name="Medicine", is_clinical=True)
        self.admin = self._make_staff("sup_admin", "Hospital administrator", "ADM-1")
        self.nurse = self._make_staff("sup_nurse", "Nurse", "NUR-1")
        self.front = self._make_staff("sup_front", "Front office", "FRT-1")
        self.doctor_user = self._make_staff("sup_doc", "Doctor", "DOC-1", dept=self.dept)
        activate_doctor(self.doctor_user.staff_profile)
        self.doctor = PractitionerProfile.objects.create(
            staff=self.doctor_user.staff_profile,
            council=PractitionerProfile.Council.NMC,
            registration_no="NMC-SUP-1",
            specialty="General",
        )
        self.patient = register_patient(
            facility=self.facility,
            registered_by=self.front,
            data={
                "name": "Sita Gurung",
                "sex": "F",
                "dob": date(1992, 4, 10),
                "contacts": [{"kind": "mobile", "value": "9800001001", "is_primary": True}],
            },
        )
        self.patient2 = register_patient(
            facility=self.facility,
            registered_by=self.front,
            data={
                "name": "Ram Gurung",
                "sex": "M",
                "dob": date(1988, 6, 12),
                "contacts": [{"kind": "mobile", "value": "9800001002", "is_primary": True}],
            },
        )
        self.headers = {"HTTP_X_TENANT_SLUG": "sup-hosp", "HTTP_X_FACILITY_CODE": "H01"}
        self.other_headers = {"HTTP_X_TENANT_SLUG": "other-sup", "HTTP_X_FACILITY_CODE": "H99"}

    def _make_staff(self, username, role_name, staff_code, *, facility=None, dept=None):
        fac = facility or self.facility
        user = User.objects.create_user(username, f"{username}@sup.local", "Pass12345!")
        StaffProfile.objects.create(
            staff_code=staff_code,
            full_name=username,
            user=user,
            facility=fac,
            department=dept,
        )
        RoleAssignment.objects.create(
            user=user,
            group=Group.objects.get(name=role_name),
            facility=fac,
            valid_from=date(2026, 1, 1),
        )
        return user

    def client_for(self, user, headers=None):
        client = APIClient()
        client.force_authenticate(user=user)
        client.defaults.update(headers or self.headers)
        return client

    def make_ipd_setup(self):
        ipd_services.save_charge_rule(
            facility=self.facility,
            user=self.admin,
            unit="day_24h",
            move_rule="first",
        )
        self.ward = Ward.objects.create(facility=self.facility, code="W1", name="General Ward", created_by=self.admin)
        self.room = Room.objects.create(facility=self.facility, ward=self.ward, code="R101", created_by=self.admin)
        self.bed_class = BedClass.objects.create(facility=self.facility, code="GEN", name="General", created_by=self.admin)
        self.bed = Bed.objects.create(
            facility=self.facility,
            room=self.room,
            bed_class=self.bed_class,
            code="B01",
            status_since=timezone.now(),
            created_by=self.admin,
        )
        self.bed2 = Bed.objects.create(
            facility=self.facility,
            room=self.room,
            bed_class=self.bed_class,
            code="B02",
            status_since=timezone.now(),
            created_by=self.admin,
        )
        self.admission = ipd_services.admit(
            facility=self.facility,
            patient=self.patient,
            bed_id=self.bed.pk,
            department=self.dept,
            doctor=self.doctor,
            diagnosis="Observation",
            user=self.doctor_user,
        )
        return self.admission


class SupportWorkflowTests(SupportTestMixin, TestCase):
    def setUp(self):
        self.setup_hospital()

    def test_cssd_failed_cycle_blocks_release_and_passed_cycle_traces_patient(self):
        admin_c = self.client_for(self.admin)
        nurse_c = self.client_for(self.nurse)

        machine = admin_c.post(
            "/api/v1/support/cssd/machines/",
            {"code": "AUT-1", "name": "Main Autoclave", "machine_type": "autoclave"},
            format="json",
        )
        self.assertEqual(machine.status_code, 201, machine.content)
        tray = admin_c.post(
            "/api/v1/support/cssd/trays/",
            {"code": "TR-LAP", "name": "Laparotomy Set", "item_summary": "Forceps x4"},
            format="json",
        )
        self.assertEqual(tray.status_code, 201)
        tray_id = tray.data["id"]

        # Nurse has cssd.read only -> POST denied (403), GET allowed (200)
        self.assertEqual(nurse_c.get("/api/v1/support/cssd/trays/").status_code, 200)
        self.assertEqual(
            nurse_c.post("/api/v1/support/cssd/trays/", {"code": "X", "name": "X"}, format="json").status_code,
            403,
        )

        # Start cycle and fail BI -> tray returns to dirty and release is refused (409)
        c1 = admin_c.post(
            "/api/v1/support/cssd/cycles/",
            {"machine_id": machine.data["id"], "tray_ids": [tray_id], "temperature_c": "134.00", "pressure_kpa": "210.00"},
            format="json",
        )
        self.assertEqual(c1.status_code, 201)
        done_fail = admin_c.post(
            f"/api/v1/support/cssd/cycles/{c1.data['id']}/complete/",
            {"bi_result": "fail", "ci_result": "pass"},
            format="json",
        )
        self.assertEqual(done_fail.status_code, 200)
        self.assertEqual(done_fail.data["status"], "failed")
        self.assertEqual(InstrumentTray.objects.get(pk=tray_id).status, "dirty")

        blocked = admin_c.post(
            "/api/v1/support/cssd/issues/",
            {"tray_id": tray_id, "destination_label": "OT-1"},
            format="json",
        )
        self.assertEqual(blocked.status_code, 409)

        # Start second cycle, pass both BI & CI -> sterile -> issue to OT operation with patient traceability
        rule = TheatreChargeRule.objects.create(facility=self.facility, block_minutes=30, created_by=self.admin)
        theatre = Theatre.objects.create(facility=self.facility, code="OT1", name="Theatre 1", created_by=self.admin)
        proc = Procedure.objects.create(facility=self.facility, code="APP", name="Appendectomy", created_by=self.admin)
        op = Operation.objects.create(
            facility=self.facility,
            number="OT-2083-0000001",
            patient=self.patient,
            department=self.dept,
            procedure=proc,
            side="right",
            urgency="elective",
            anaesthesia="local",
            theatre=theatre,
            surgeon=self.doctor,
            starts_at=timezone.now() + timedelta(hours=1),
            ends_at=timezone.now() + timedelta(hours=2),
            charge_rule=rule,
            created_by=self.admin,
        )
        c2 = admin_c.post(
            "/api/v1/support/cssd/cycles/",
            {"machine_id": machine.data["id"], "tray_ids": [tray_id]},
            format="json",
        )
        self.assertEqual(c2.status_code, 201)
        admin_c.post(
            f"/api/v1/support/cssd/cycles/{c2.data['id']}/complete/",
            {"bi_result": "pass", "ci_result": "pass"},
            format="json",
        )
        issued = admin_c.post(
            "/api/v1/support/cssd/issues/",
            {"tray_id": tray_id, "operation_id": str(op.pk), "issued_to_name": "Scrub Nurse"},
            format="json",
        )
        self.assertEqual(issued.status_code, 201, issued.content)
        self.assertEqual(issued.data["patient_uhid"], self.patient.uhid)

        # Module off blocked while tray is issued
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "cssd", False)

        # Return & decontaminate -> tray becomes dirty again and module can be turned off
        ret = admin_c.post(
            f"/api/v1/support/cssd/issues/{issued.data['id']}/return/",
            {"decontamination_notes": "Washer disinfector complete", "mark_decontaminated": True},
            format="json",
        )
        self.assertEqual(ret.status_code, 200)
        self.assertEqual(ret.data["status"], "decontaminated")
        self.assertEqual(InstrumentTray.objects.get(pk=tray_id).status, "dirty")

    def test_dietary_orders_supersede_and_kitchen_meal_delivery(self):
        nurse_c = self.client_for(self.nurse)
        admin_c = self.client_for(self.admin)
        admission = self.make_ipd_setup()

        dt1 = admin_c.post("/api/v1/support/dietary/types/", {"code": "DIAB", "name": "Diabetic"}, format="json")
        dt2 = admin_c.post("/api/v1/support/dietary/types/", {"code": "NPO", "name": "Nil Per Oral", "is_npo": True}, format="json")
        self.assertEqual(dt1.status_code, 201)
        self.assertEqual(dt2.status_code, 201)

        o1 = nurse_c.post(
            "/api/v1/support/dietary/orders/",
            {"admission_id": str(admission.pk), "diet_type_id": dt1.data["id"], "allergies_note": "Peanuts"},
            format="json",
        )
        self.assertEqual(o1.status_code, 201)

        # Placing a second order supersedes the first
        o2 = nurse_c.post(
            "/api/v1/support/dietary/orders/",
            {"admission_id": str(admission.pk), "diet_type_id": dt2.data["id"], "meal_notes": "Pre-op fasting"},
            format="json",
        )
        self.assertEqual(o2.status_code, 201)
        self.assertEqual(DietOrder.objects.get(pk=o1.data["id"]).status, "superseded")

        meals = nurse_c.get(
            f"/api/v1/support/dietary/kitchen-meals/?ward_id={self.ward.pk}&meal_slot=lunch"
        )
        self.assertEqual(meals.status_code, 200)
        self.assertEqual(len(meals.data), 1)
        self.assertEqual(meals.data[0]["diet_type_code"], "NPO")
        self.assertEqual(meals.data[0]["delivery_status"], "pending")

        confirm = nurse_c.post(
            "/api/v1/support/dietary/kitchen-meals/",
            {"diet_order_id": o2.data["id"], "meal_slot": "lunch", "delivery_status": "skipped", "notes": "NPO fasting"},
            format="json",
        )
        self.assertEqual(confirm.status_code, 200)
        self.assertEqual(confirm.data["status"], "skipped")

        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "dietary", False)

    def test_housekeeping_ipd_vacated_auto_trigger_and_laundry(self):
        admin_c = self.client_for(self.admin)
        admission = self.make_ipd_setup()

        # Transfer patient from bed -> bed2; bed becomes VACATED and auto-triggers a pending CleaningTask!
        ipd_services.transfer(
            facility=self.facility,
            admission_id=admission.pk,
            bed_id=self.bed2.pk,
            reason="Step down",
            user=self.nurse,
        )
        self.bed.refresh_from_db()
        self.assertEqual(self.bed.status, Bed.Status.VACATED)
        task = CleaningTask.objects.get(facility=self.facility, bed=self.bed)
        self.assertEqual((task.status, task.source), ("pending", "bed_vacated"))

        # Transitions: pending -> in_progress -> completed -> verified
        self.assertEqual(
            admin_c.post(f"/api/v1/support/housekeeping/tasks/{task.pk}/transition/", {"status": "completed"}, format="json").status_code,
            409,
        )
        self.assertEqual(
            admin_c.post(f"/api/v1/support/housekeeping/tasks/{task.pk}/transition/", {"status": "in_progress"}, format="json").status_code,
            200,
        )
        self.assertEqual(
            admin_c.post(f"/api/v1/support/housekeeping/tasks/{task.pk}/transition/", {"status": "completed"}, format="json").status_code,
            200,
        )
        verified = admin_c.post(
            f"/api/v1/support/housekeeping/tasks/{task.pk}/transition/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(verified.status_code, 200)
        self.assertEqual(verified.data["status"], "verified")

        # Laundry batch workflow
        batch = admin_c.post(
            "/api/v1/support/housekeeping/laundry/",
            {"ward_id": str(self.ward.pk), "item_description": "Bedsheets", "sent_count": 12},
            format="json",
        )
        self.assertEqual(batch.status_code, 201)
        self.assertEqual(
            admin_c.post(
                f"/api/v1/support/housekeeping/laundry/{batch.data['id']}/transition/",
                {"status": "washed"},
                format="json",
            ).status_code,
            200,
        )
        ret = admin_c.post(
            f"/api/v1/support/housekeeping/laundry/{batch.data['id']}/transition/",
            {"status": "returned", "returned_count": 12},
            format="json",
        )
        self.assertEqual(ret.status_code, 200)
        self.assertEqual(ret.data["returned_count"], 12)

    def test_ambulance_trip_lifecycle_and_charge_capture(self):
        front_c = self.client_for(self.front)
        veh = front_c.post(
            "/api/v1/support/ambulance/vehicles/",
            {"code": "AMB-1", "plate_number": "BA-1-CHA-1001", "vehicle_type": "als"},
            format="json",
        )
        self.assertEqual(veh.status_code, 201)
        trip = front_c.post(
            "/api/v1/support/ambulance/trips/",
            {
                "vehicle_id": veh.data["id"],
                "patient_id": str(self.patient.pk),
                "pickup_location": "Patan",
                "drop_location": "Hospital ER",
                "start_odometer": 12000,
            },
            format="json",
        )
        self.assertEqual(trip.status_code, 201)
        self.assertTrue(trip.data["trip_number"].startswith("AMB/"))

        # Second active dispatch on same vehicle refused
        dup = front_c.post(
            "/api/v1/support/ambulance/trips/",
            {"vehicle_id": veh.data["id"], "pickup_location": "A", "drop_location": "B", "start_odometer": 12010},
            format="json",
        )
        self.assertEqual(dup.status_code, 409)

        # Invalid odometer on completion refused
        bad_odo = front_c.post(
            f"/api/v1/support/ambulance/trips/{trip.data['id']}/action/",
            {"action": "complete", "end_odometer": 11900},
            format="json",
        )
        self.assertEqual(bad_odo.status_code, 400)

        done = front_c.post(
            f"/api/v1/support/ambulance/trips/{trip.data['id']}/action/",
            {"action": "complete", "end_odometer": 12015},
            format="json",
        )
        self.assertEqual(done.status_code, 200)
        charge = PendingCharge.objects.get(source_module="ambulance", source_id=trip.data["id"])
        self.assertEqual((charge.service_code, charge.unit_price, charge.patient_id), ("AMB-TRIP", None, self.patient.pk))

    def test_biomedical_assets_pm_and_breakdown(self):
        admin_c = self.client_for(self.admin)
        asset = admin_c.post(
            "/api/v1/support/biomedical/assets/",
            {"asset_tag": "BIO-101", "name": "Ventilator", "serial_number": "SN-999"},
            format="json",
        )
        self.assertEqual(asset.status_code, 201)
        pm = admin_c.post(
            "/api/v1/support/biomedical/maintenance/",
            {"asset_id": asset.data["id"], "title": "Quarterly calibration", "interval_days": 90, "next_due_on": "2026-12-30"},
            format="json",
        )
        self.assertEqual(pm.status_code, 201)
        pm_done = admin_c.post(
            f"/api/v1/support/biomedical/maintenance/{pm.data['id']}/complete/",
            {"performed_on": "2026-12-30"},
            format="json",
        )
        self.assertEqual(pm_done.status_code, 200)
        self.assertEqual(pm_done.data["next_due_on"], "2027-03-30")

        tkt = admin_c.post(
            "/api/v1/support/biomedical/tickets/",
            {"asset_id": asset.data["id"], "reported_issue": "O2 sensor fault", "priority": "critical"},
            format="json",
        )
        self.assertEqual(tkt.status_code, 201)
        self.assertEqual(EquipmentAsset.objects.get(pk=asset.data["id"]).status, "down")

        admin_c.post(
            f"/api/v1/support/biomedical/tickets/{tkt.data['id']}/action/",
            {"action": "assign"},
            format="json",
        )
        res = admin_c.post(
            f"/api/v1/support/biomedical/tickets/{tkt.data['id']}/action/",
            {"action": "resolve", "resolution_notes": "Replaced sensor", "parts_cost_note": "NPR 8500"},
            format="json",
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(EquipmentAsset.objects.get(pk=asset.data["id"]).status, "operational")

    def test_mrd_folder_coding_and_append_only_registers(self):
        admin_c = self.client_for(self.admin)
        folder = admin_c.post(
            "/api/v1/support/mrd/folders/",
            {"patient_id": str(self.patient.pk), "current_location": "Rack A-3"},
            format="json",
        )
        self.assertEqual(folder.status_code, 201)
        past_due = (timezone.now() - timedelta(days=1)).isoformat()
        self.assertEqual(
            admin_c.post(f"/api/v1/support/mrd/folders/{folder.data['id']}/borrow/", {"due_back_at": past_due}, format="json").status_code,
            400,
        )
        future_due = (timezone.now() + timedelta(days=2)).isoformat()
        borrowed = admin_c.post(
            f"/api/v1/support/mrd/folders/{folder.data['id']}/borrow/",
            {"due_back_at": future_due, "current_location": "OPD Room 2"},
            format="json",
        )
        self.assertEqual(borrowed.status_code, 200)
        self.assertEqual(borrowed.data["status"], "borrowed")

        ret = admin_c.post(
            f"/api/v1/support/mrd/folders/{folder.data['id']}/return/",
            {"current_location": "Rack A-3"},
            format="json",
        )
        self.assertEqual(ret.status_code, 200)
        self.assertEqual(ret.data["status"], "in_mrd")

        # Coding review requires closed encounter
        enc = emr_services.open_direct_encounter(
            facility=self.facility,
            department=self.dept,
            patient=self.patient,
            encounter_type=Encounter.Type.IPD,
            practitioner=self.doctor,
        )
        self.assertEqual(
            admin_c.post(
                "/api/v1/support/mrd/coding-reviews/",
                {"encounter_id": enc.pk, "icd_codes": [{"code": "J18.9", "description": "Pneumonia"}], "sign_off": True},
                format="json",
            ).status_code,
            409,
        )
        enc.status = Encounter.Status.COMPLETED
        enc.closed_at = timezone.now()
        enc.save(update_fields=["status", "closed_at"])
        rev = admin_c.post(
            "/api/v1/support/mrd/coding-reviews/",
            {"encounter_id": enc.pk, "icd_codes": [{"code": "J18.9", "description": "Pneumonia"}], "sign_off": True},
            format="json",
        )
        self.assertEqual(rev.status_code, 201)
        self.assertEqual(rev.data["status"], "signed_off")

        # Birth & Death registers are append-only + correction-append-only
        birth = admin_c.post(
            "/api/v1/support/mrd/birth-register/",
            {"mother_id": str(self.patient.pk), "sex": "F", "birth_datetime": timezone.now().isoformat(), "weight_grams": 3100},
            format="json",
        )
        self.assertEqual(birth.status_code, 201)
        row = BirthRegister.objects.get(pk=birth.data["id"])
        with self.assertRaises(AppendOnlyError):
            row.delete()
        with self.assertRaises(AppendOnlyError):
            BirthRegister.objects.filter(pk=row.pk).update(weight_grams=3200)

        corr = admin_c.post(
            "/api/v1/support/mrd/birth-register/",
            {
                "mother_id": str(self.patient.pk),
                "sex": "F",
                "birth_datetime": timezone.now().isoformat(),
                "weight_grams": 3150,
                "corrects_id": str(row.pk),
                "correction_reason": "Scale calibration adjustment",
            },
            format="json",
        )
        self.assertEqual(corr.status_code, 201)

        death = admin_c.post(
            "/api/v1/support/mrd/death-register/",
            {"patient_id": str(self.patient2.pk), "death_datetime": timezone.now().isoformat(), "cause_of_death": "Cardiac arrest"},
            format="json",
        )
        self.assertEqual(death.status_code, 201)
        drow = DeathRegister.objects.get(pk=death.data["id"])
        with self.assertRaises(AppendOnlyError):
            drow.delete()

    def test_feedback_sla_config_and_breach_detection(self):
        front_c = self.client_for(self.front)
        admin_c = self.client_for(self.admin)
        cfg = admin_c.put(
            "/api/v1/support/feedback/config/",
            {"praise_sla_hours": 72, "complaint_sla_hours": 24, "grievance_sla_hours": 4},
            format="json",
        )
        self.assertEqual(cfg.status_code, 200)

        entry = front_c.post(
            "/api/v1/support/feedback/entries/",
            {"entry_type": "grievance", "category": "Billing", "summary": "Overcharge query", "patient_id": str(self.patient.pk)},
            format="json",
        )
        self.assertEqual(entry.status_code, 201)
        self.assertEqual(entry.data["sla_target_hours"], 4)
        self.assertFalse(entry.data["is_sla_breached"])

        # Force due_at into the past to verify breach flag
        FeedbackEntry.objects.filter(pk=entry.data["id"]).update(sla_due_at=timezone.now() - timedelta(hours=1))
        listed = front_c.get("/api/v1/support/feedback/entries/")
        self.assertTrue(listed.data[0]["is_sla_breached"])

        # Resolving requires response note
        self.assertEqual(
            admin_c.post(
                f"/api/v1/support/feedback/entries/{entry.data['id']}/update/",
                {"status": "resolved", "response_note": ""},
                format="json",
            ).status_code,
            400,
        )
        resolved = admin_c.post(
            f"/api/v1/support/feedback/entries/{entry.data['id']}/update/",
            {"status": "resolved", "response_note": "Explained line items"},
            format="json",
        )
        self.assertEqual(resolved.status_code, 200)
        self.assertEqual(resolved.data["status"], "resolved")

    def test_cross_tenant_rls_and_module_off_isolation(self):
        admin_c = self.client_for(self.admin)
        other_admin = self._make_staff("other_adm", "Hospital administrator", "O-ADM", facility=self.other_facility)
        other_c = self.client_for(other_admin, headers=self.other_headers)

        admin_c.post(
            "/api/v1/support/ambulance/vehicles/",
            {"code": "H1-AMB", "plate_number": "H1-111", "vehicle_type": "bls"},
            format="json",
        )
        self.assertEqual(len(other_c.get("/api/v1/support/ambulance/vehicles/").data), 0)

        with tenant_context(self.other_tenant):
            self.assertEqual(AmbulanceVehicle.objects.count(), 0)
        with tenant_context(self.tenant):
            self.assertEqual(AmbulanceVehicle.objects.count(), 1)

        # Module disabled -> 403
        set_module_enabled(self.facility, "ambulance", False)
        self.assertEqual(admin_c.get("/api/v1/support/ambulance/vehicles/").status_code, 403)

    def test_patient_merge_blocked_by_open_support_records(self):
        veh = AmbulanceVehicle.objects.create(facility=self.facility, code="A1", plate_number="P1", created_by=self.admin)
        trip = AmbulanceTrip.objects.create(
            facility=self.facility,
            trip_number="AMB/2083-84/00001",
            vehicle=veh,
            patient=self.patient,
            pickup_location="Home",
            drop_location="ER",
            start_odometer=100,
            dispatched_at=timezone.now(),
            created_by=self.admin,
        )
        folder = RecordFolder.objects.create(
            facility=self.facility,
            folder_number="MRD/2083-84/00001",
            patient=self.patient,
            current_location="Desk",
            status=RecordFolder.Status.BORROWED,
            borrowed_at=timezone.now(),
            due_back_at=timezone.now() + timedelta(days=1),
            created_by=self.admin,
        )
        enc = emr_services.open_direct_encounter(
            facility=self.facility,
            department=self.dept,
            patient=self.patient,
            encounter_type=Encounter.Type.IPD,
            practitioner=self.doctor,
        )
        enc.status = Encounter.Status.COMPLETED
        enc.closed_at = timezone.now()
        enc.save(update_fields=["status", "closed_at"])
        review = CodingReview.objects.create(
            facility=self.facility,
            encounter=enc,
            patient=self.patient,
            status=CodingReview.Status.PENDING,
            created_by=self.admin,
        )
        admission = self.make_ipd_setup()
        diet_type = DietType.objects.create(facility=self.facility, code="NORM", name="Normal", created_by=self.admin)
        diet = DietOrder.objects.create(
            facility=self.facility,
            admission=admission,
            patient=self.patient,
            diet_type=diet_type,
            ordered_at=timezone.now(),
            created_by=self.nurse,
        )

        _, summary = inspect_pair(self.patient, self.patient2, self.facility)
        joined = " ".join(summary["blockers"])
        self.assertIn("ambulance trip", joined)
        self.assertIn("MRD record folder", joined)
        self.assertIn("coding review", joined)
        self.assertIn("diet order", joined)

        # Resolve them all
        trip.status = AmbulanceTrip.Status.CANCELLED
        trip.cancelled_at = timezone.now()
        trip.cancel_reason = "Done"
        trip.save()
        folder.status = RecordFolder.Status.IN_MRD
        folder.save()
        review.status = CodingReview.Status.SIGNED_OFF
        review.signed_off_at = timezone.now()
        review.save()
        diet.status = DietOrder.Status.STOPPED
        diet.stopped_at = timezone.now()
        diet.save()

        _, clean_summary = inspect_pair(self.patient, self.patient2, self.facility)
        # Note: IPD open admission still blocks merge, verify support blockers are gone
        clean_joined = " ".join(clean_summary["blockers"])
        self.assertNotIn("ambulance trip", clean_joined)
        self.assertNotIn("MRD record folder", clean_joined)
        self.assertNotIn("coding review", clean_joined)
        self.assertNotIn("diet order", clean_joined)
