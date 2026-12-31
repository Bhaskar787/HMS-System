from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from threading import Barrier

from django.contrib.auth.models import Group
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.charges.models import PendingCharge
from apps.core.errors import AppendOnlyError
from apps.core.modules import ModuleLockedError, set_module_enabled
from apps.core.tenant_context import tenant_context
from apps.core.tenants import onboard_tenant
from apps.identity.models import RoleAssignment, StaffProfile, User
from apps.identity.rbac import sync_rbac
from apps.patients.merge_services import inspect_pair
from apps.patients.models import Patient

from .models import BloodComponent, BloodDonation, BloodDonor, DonorScreening, TransfusionReaction
from .services import (
    collect_donation,
    create_blood_request,
    issue_blood_unit,
    perform_crossmatch,
    record_donor_screening,
    record_tti_screening,
    register_donor,
    save_settings,
)


def _setup_bb_hospital(slug="bb-hosp", code="B01"):
    sync_rbac()
    tenant, facility = onboard_tenant(
        slug=slug,
        name=f"Hospital {slug}",
        plan_code="enterprise",
        facility_code=code,
        facility_name=f"Campus {code}",
    )
    set_module_enabled(facility, "blood_bank", True)
    return tenant, facility


def _make_user(facility, username, role_name):
    user = User.objects.create_user(username, f"{username}@bb.local", "Pass12345!")
    StaffProfile.objects.create(staff_code=username.upper(), full_name=username.title(), user=user, facility=facility)
    RoleAssignment.objects.create(
        user=user,
        group=Group.objects.get(name=role_name),
        facility=facility,
        valid_from=date(2026, 1, 1),
    )
    return user


def _make_patient(facility, uhid="A01-000201", name="Hari Bahadur"):
    return Patient.objects.create(
        registered_facility=facility,
        uhid=uhid,
        name=name,
        sex="M",
        dob=date(1985, 3, 15),
    )


class BloodBankWorkflowTests(TestCase):
    def setUp(self):
        self.tenant, self.facility = _setup_bb_hospital()
        self.tech = _make_user(self.facility, "bb_tech", "Lab technologist")
        self.pathologist = _make_user(self.facility, "bb_path", "Pathologist")
        self.doctor = _make_user(self.facility, "bb_doc", "Doctor")
        self.nurse = _make_user(self.facility, "bb_nurse", "Nurse")
        self.patient = _make_patient(self.facility)
        self.headers = {"HTTP_X_TENANT_SLUG": "bb-hosp", "HTTP_X_FACILITY_CODE": "B01"}

    def _client(self, user):
        c = APIClient()
        c.force_authenticate(user)
        return c

    def test_reactive_tti_unit_is_quarantined_and_never_issued(self):
        tech_c = self._client(self.tech)
        path_c = self._client(self.pathologist)
        doc_c = self._client(self.doctor)

        # Configure facility thresholds
        self.assertEqual(
            path_c.put(
                "/api/v1/blood-bank/settings/",
                {
                    "min_haemoglobin_g_dl": "12.50",
                    "min_weight_kg": "50.00",
                    "min_donation_interval_days": 90,
                    "crossmatch_validity_hours": 72,
                },
                format="json",
                **self.headers,
            ).status_code,
            200,
        )

        donor = tech_c.post(
            "/api/v1/blood-bank/donors/",
            {"full_name": "Ram Thapa", "phone": "9800000001", "abo_group": "O", "rh_factor": "pos", "age_years": 28},
            format="json",
            **self.headers,
        )
        self.assertEqual(donor.status_code, 201)
        donor_id = donor.data["id"]

        # Screening below facility min Hb refused if passed=True
        bad_screen = tech_c.post(
            f"/api/v1/blood-bank/donors/{donor_id}/screenings/",
            {
                "haemoglobin_g_dl": "10.00",
                "bp_systolic": 120,
                "bp_diastolic": 80,
                "weight_kg": "65.00",
                "questionnaire_passed": True,
                "passed": True,
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(bad_screen.status_code, 400)

        # Valid screening
        screen = tech_c.post(
            f"/api/v1/blood-bank/donors/{donor_id}/screenings/",
            {
                "haemoglobin_g_dl": "14.00",
                "bp_systolic": 120,
                "bp_diastolic": 80,
                "weight_kg": "65.00",
                "questionnaire_passed": True,
                "passed": True,
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(screen.status_code, 201)
        with self.assertRaises(AppendOnlyError):
            DonorScreening.objects.get(pk=screen.data["id"]).delete()

        # Collect donation with 1 PRBC component (quarantined)
        exp = (timezone.now() + timedelta(days=30)).isoformat()
        donation = tech_c.post(
            "/api/v1/blood-bank/donations/",
            {
                "donor_id": donor_id,
                "screening_id": screen.data["id"],
                "volume_ml": 450,
                "components": [{"component_type": "prbc", "volume_ml": 280, "expires_at": exp}],
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(donation.status_code, 201, donation.content)
        donation_id = donation.data["id"]
        comp_id = donation.data["components"][0]["id"]
        self.assertEqual(donation.data["components"][0]["status"], "quarantined")

        # Mark HBV reactive -> unit stays quarantined, cannot be released or crossmatched
        tti = tech_c.post(
            f"/api/v1/blood-bank/donations/{donation_id}/tti/",
            {
                "hiv_status": "negative",
                "hbv_status": "reactive",
                "hcv_status": "negative",
                "syphilis_status": "negative",
                "malaria_status": "negative",
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(tti.status_code, 200)
        self.assertEqual(tti.data["tti_status"], "reactive")
        self.assertEqual(tti.data["components"][0]["status"], "quarantined")

        # Pathologist cannot release reactive component
        self.assertEqual(
            path_c.post(f"/api/v1/blood-bank/components/{comp_id}/release/", **self.headers).status_code,
            409,
        )

        # Blood request cannot crossmatch reactive component
        req = doc_c.post(
            "/api/v1/blood-bank/requests/",
            {
                "patient_id": str(self.patient.pk),
                "component_type": "prbc",
                "units_requested": 1,
                "urgency": "urgent",
                "patient_abo": "O",
                "patient_rh": "pos",
                "indication": "Severe anaemia",
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(req.status_code, 201)
        cm = tech_c.post(
            f"/api/v1/blood-bank/requests/{req.data['id']}/crossmatch/",
            {"component_id": comp_id, "major_compatible": True, "minor_compatible": True},
            format="json",
            **self.headers,
        )
        self.assertEqual(cm.status_code, 409)

    def test_cleared_donation_crossmatch_issue_charge_transfusion_reaction_and_blockers(self):
        tech_c = self._client(self.tech)
        doc_c = self._client(self.doctor)
        nurse_c = self._client(self.nurse)

        save_settings(facility=self.facility, crossmatch_validity_hours=48)
        donor = register_donor(
            facility=self.facility, full_name="Gita Rai", phone="9800000002", abo_group="A", rh_factor="pos"
        )
        screening = record_donor_screening(
            facility=self.facility,
            donor_id=donor.pk,
            haemoglobin_g_dl=Decimal("13.2"),
            bp_systolic=118,
            bp_diastolic=76,
            weight_kg=Decimal("58"),
            questionnaire_passed=True,
            passed=True,
            actor=self.tech,
        )
        exp_6d = timezone.now() + timedelta(days=6)
        donation = collect_donation(
            facility=self.facility,
            donor_id=donor.pk,
            screening_id=screening.pk,
            volume_ml=450,
            actor=self.tech,
            components=[{"component_type": "prbc", "volume_ml": 270, "expires_at": exp_6d}],
        )
        record_tti_screening(
            facility=self.facility,
            donation_id=donation.pk,
            hiv_status="negative",
            hbv_status="negative",
            hcv_status="negative",
            syphilis_status="negative",
            malaria_status="negative",
            actor=self.tech,
        )
        comp = donation.components.first()
        comp.refresh_from_db()
        self.assertEqual(comp.status, BloodComponent.Status.AVAILABLE)

        # 7-day expiry alert includes this unit
        alerts = tech_c.get("/api/v1/blood-bank/expiry-alerts/", **self.headers)
        self.assertEqual(alerts.status_code, 200)
        self.assertEqual(len(alerts.data["days_7"]), 1)

        # Create blood request, crossmatch, and issue
        req = doc_c.post(
            "/api/v1/blood-bank/requests/",
            {
                "patient_id": str(self.patient.pk),
                "component_type": "prbc",
                "units_requested": 1,
                "patient_abo": "A",
                "patient_rh": "pos",
            },
            format="json",
            **self.headers,
        ).data
        cm = tech_c.post(
            f"/api/v1/blood-bank/requests/{req['id']}/crossmatch/",
            {"component_id": str(comp.pk), "major_compatible": True, "minor_compatible": True},
            format="json",
            **self.headers,
        )
        self.assertEqual(cm.status_code, 201)

        # Open request / reserved unit blocks patient merge and module disable
        other_pt = _make_patient(self.facility, uhid="A01-000202", name="Hari Duplicate")
        from django.db import transaction
        with transaction.atomic():
            _, summary = inspect_pair(other_pt, self.patient, self.facility)
        self.assertIn("Open blood requests exist. Issue or cancel them first.", summary["blockers"])
        self.assertIn("Reserved or issued blood units are awaiting release or transfusion.", summary["blockers"])
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "blood_bank", False)

        # Doctor denied issuing unit (only Lab tech / Pathologist)
        self.assertEqual(
            doc_c.post(
                f"/api/v1/blood-bank/requests/{req['id']}/issue/",
                {"crossmatch_id": cm.data["id"], "issued_to": "ICU Bed 2"},
                format="json",
                **self.headers,
            ).status_code,
            403,
        )

        # Lab tech issues unit -> captures unpriced BB-prbc charge
        issued = tech_c.post(
            f"/api/v1/blood-bank/requests/{req['id']}/issue/",
            {"crossmatch_id": cm.data["id"], "issued_to": "ICU Bed 2"},
            format="json",
            **self.headers,
        )
        self.assertEqual(issued.status_code, 201, issued.content)
        charge = PendingCharge.objects.get(source_module="blood_bank", source_id=issued.data["id"])
        self.assertEqual(charge.service_code, "BB-prbc")
        self.assertIsNone(charge.unit_price)

        # Nurse starts transfusion & logs reaction stopping transfusion
        tr = nurse_c.post(
            f"/api/v1/blood-bank/issues/{issued.data['id']}/transfusion/start/",
            {"pre_vitals": {"temp_c": "36.8", "bp": "115/75"}},
            format="json",
            **self.headers,
        )
        self.assertEqual(tr.status_code, 201)
        rxn = nurse_c.post(
            f"/api/v1/blood-bank/transfusions/{tr.data['id']}/reactions/",
            {
                "severity": "moderate",
                "reaction_type": "Febrile non-haemolytic",
                "symptoms": "Chills and fever 38.5C",
                "action_taken": "Stopped transfusion, notified MO",
                "stop_transfusion": True,
            },
            format="json",
            **self.headers,
        )
        self.assertEqual(rxn.status_code, 201)
        with self.assertRaises(AppendOnlyError):
            TransfusionReaction.objects.get(pk=rxn.data["id"]).delete()

        comp.refresh_from_db()
        self.assertEqual(comp.status, BloodComponent.Status.TRANSFUSED)
        # Now blood_bank module can be switched off cleanly
        set_module_enabled(self.facility, "blood_bank", False)

    def test_cross_tenant_rls_isolation(self):
        other_tenant, other_fac = _setup_bb_hospital(slug="bb-other", code="B02")
        register_donor(
            facility=self.facility, full_name="Donor One", phone="9800000010", abo_group="B", rh_factor="neg"
        )
        other_tech = _make_user(other_fac, "other_bb_tech", "Lab technologist")
        res = self._client(other_tech).get(
            "/api/v1/blood-bank/donors/", HTTP_X_TENANT_SLUG="bb-other", HTTP_X_FACILITY_CODE="B02"
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data, [])
        with tenant_context(other_tenant.id):
            self.assertEqual(BloodDonor.objects.count(), 0)


class BloodBankConcurrencyTests(TransactionTestCase):
    def setUp(self):
        self.tenant, self.facility = _setup_bb_hospital(slug="bb-conc", code="B03")
        self.tech = _make_user(self.facility, "bb_conc_tech", "Lab technologist")
        self.doc = _make_user(self.facility, "bb_conc_doc", "Doctor")
        self.p1 = _make_patient(self.facility, uhid="A01-000301", name="Patient One")
        self.p2 = _make_patient(self.facility, uhid="A01-000302", name="Patient Two")
        save_settings(facility=self.facility, crossmatch_validity_hours=48)
        donor = register_donor(
            facility=self.facility, full_name="Conc Donor", phone="9800000099", abo_group="O", rh_factor="neg"
        )
        screening = record_donor_screening(
            facility=self.facility,
            donor_id=donor.pk,
            haemoglobin_g_dl=Decimal("14.0"),
            bp_systolic=120,
            bp_diastolic=80,
            weight_kg=Decimal("70"),
            questionnaire_passed=True,
            passed=True,
            actor=self.tech,
        )
        donation = collect_donation(
            facility=self.facility,
            donor_id=donor.pk,
            screening_id=screening.pk,
            volume_ml=450,
            actor=self.tech,
            components=[{"component_type": "prbc", "volume_ml": 280, "expires_at": timezone.now() + timedelta(days=30)}],
        )
        record_tti_screening(
            facility=self.facility,
            donation_id=donation.pk,
            hiv_status="negative",
            hbv_status="negative",
            hcv_status="negative",
            syphilis_status="negative",
            malaria_status="negative",
            actor=self.tech,
        )
        self.comp = donation.components.first()
        self.req1 = create_blood_request(
            facility=self.facility,
            patient_id=self.p1.pk,
            component_type="prbc",
            units_requested=1,
            patient_abo="O",
            patient_rh="neg",
            actor=self.doc,
        )
        self.req2 = create_blood_request(
            facility=self.facility,
            patient_id=self.p2.pk,
            component_type="prbc",
            units_requested=1,
            patient_abo="O",
            patient_rh="neg",
            actor=self.doc,
        )

    def test_concurrent_crossmatch_and_issue_cannot_double_reserve_or_double_issue(self):
        cm_barrier = Barrier(2, timeout=20)

        def try_crossmatch(req):
            close_old_connections()
            try:
                cm_barrier.wait()
                return perform_crossmatch(
                    facility=self.facility,
                    request_id=req.pk,
                    component_id=self.comp.pk,
                    major_compatible=True,
                    minor_compatible=True,
                    actor=self.tech,
                )
            except Exception as exc:
                return type(exc).__name__
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(try_crossmatch, [self.req1, self.req2]))

        winners = [r for r in results if not isinstance(r, str)]
        losers = [r for r in results if isinstance(r, str)]
        self.assertEqual(len(winners), 1, results)
        self.assertEqual(len(losers), 1, results)

        winning_cm = winners[0]
        winning_req = winning_cm.blood_request

        issue_barrier = Barrier(2, timeout=20)

        def try_issue(_):
            close_old_connections()
            try:
                issue_barrier.wait()
                issue_blood_unit(
                    facility=self.facility,
                    request_id=winning_req.pk,
                    crossmatch_id=winning_cm.pk,
                    issued_to="OT-1",
                    actor=self.tech,
                )
                return "ok"
            except Exception as exc:
                return type(exc).__name__
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            issue_results = list(pool.map(try_issue, range(2)))

        self.assertEqual(issue_results.count("ok"), 1, issue_results)
        self.assertEqual(issue_results.count("BloodBankConflict"), 1, issue_results)
