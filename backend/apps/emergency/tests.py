from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from apps.charges.models import PendingCharge
from apps.charges.services import cancel_charge, mark_billed
from apps.core.errors import AppendOnlyError, ModuleLockedError
from apps.core.models import Facility, SecurityAuditEvent
from apps.core.modules import ensure_facility_modules, is_module_enabled, set_module_enabled
from apps.core.tenant_context import tenant_context
from apps.core.tenants import onboard_tenant
from apps.emergency import services
from apps.emergency.models import (
    AdmissionRequest, BedStay, Disposition, EmergencyBed, EmergencySettings, EmergencyVisit, MedicoLegalCase,
    MedicoLegalVersion, TriageAssessment,
)
from apps.emergency.tests_base import API, NO_TARGETS, PASSWORD, EmergencyBase
from apps.emr import services as emr
from apps.emr.bsdate import bs_year
from apps.emr.models import Encounter
from apps.identity.models import PractitionerProfile, RolePermission
from apps.identity.rbac_catalog import permissions_for_role
from apps.patients import merge_services
from apps.patients.models import Patient

DISCHARGE = {"kind": "discharge", "summary": "Rest and return if worse."}
CASE = {"version": 0, "incident_type": "assault", "description": "SECRET-DETAIL as told by a relative."}


class ModuleAndPermissionTests(EmergencyBase, TestCase):
    def endpoints(self):
        visit, unknown = self.visit(), uuid4()
        request_id = uuid4()
        v = f"visits/{visit.pk}/"
        return [  # method, path, body, a role that may call it, a role that may not
            ("get", "settings/", None, self.nurse, self.desk), ("put", "settings/", {}, self.admin, self.doctor),
            ("get", "beds/", None, self.nurse, self.desk), ("post", "beds/", {}, self.admin, self.nurse),
            ("patch", f"beds/{unknown}/", {}, self.admin, self.nurse),
            ("get", "board/", None, self.doctor, self.desk), ("get", "visits/", None, self.nurse, self.desk),
            ("post", "visits/", {}, self.desk, self.cashier), ("get", v, None, self.nurse, self.desk),
            ("post", v + "cancel/", {}, self.desk, self.cashier),
            ("post", v + "triage/", {}, self.nurse, self.desk), ("get", v + "vitals/", None, self.nurse, self.desk),
            ("post", v + "vitals/", {}, self.nurse, self.desk), ("post", v + "doctor/", {}, self.doctor, self.desk),
            ("post", v + "bed/", {}, self.nurse, self.desk), ("delete", v + "bed/", None, self.nurse, self.desk),
            ("post", v + "disposition/", {}, self.nurse, self.desk),
            ("get", v + "mlc/", None, self.doctor, self.nurse), ("put", v + "mlc/", {}, self.doctor, self.nurse),
            ("post", v + "mlc/lock/", {}, self.doctor, self.nurse),
            ("post", v + "mlc/addenda/", {}, self.doctor, self.nurse),
            ("get", "admission-requests/", None, self.nurse, self.desk),
            ("post", f"admission-requests/{request_id}/cancel/", {}, self.doctor, self.desk),
        ]

    def test_every_endpoint_needs_its_permission(self):
        for method, path, body, allowed, denied in self.endpoints():
            with self.subTest(f"{method} {path}"):
                self.assertEqual(getattr(self.client_for(denied), method)(API + path, body, format="json").status_code, 403)
                self.assertNotIn(
                    getattr(self.client_for(allowed), method)(API + path, body, format="json").status_code, (401, 403, 500))

    def test_every_endpoint_is_closed_when_the_module_is_off(self):
        rows = self.endpoints()
        EmergencyVisit.objects.update(status="closed", closed_at=timezone.now())
        set_module_enabled(self.facility, "emergency", False)
        for method, path, body, allowed, _ in rows:
            with self.subTest(f"{method} {path}"):
                self.assertEqual(getattr(self.client_for(allowed), method)(API + path, body, format="json").status_code, 403)

    def test_module_is_off_by_default_and_needs_a_plan_with_phase_two(self):
        _, starter = onboard_tenant(
            slug="er-p1", name="P1", plan_code="starter", facility_code="E08", facility_name="P1")
        _, growth = onboard_tenant(
            slug="er-p2", name="P2", plan_code="growth", facility_code="E09", facility_name="P2")
        self.assertFalse(is_module_enabled(starter, "emergency"))
        self.assertFalse(is_module_enabled(growth, "emergency"))
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(starter, "emergency", True)

    def test_module_cannot_be_switched_off_while_patients_are_in_the_er(self):
        visit = self.visit()
        for module in ("emergency", "emr"):
            with self.assertRaises(ModuleLockedError):
                set_module_enabled(self.facility, module, False)
        services.close_visit(facility=self.facility, visit_id=visit.pk, user=self.nurse, kind="lama", data=LAMA)
        set_module_enabled(self.facility, "emergency", False)

    def test_medico_legal_permission_is_held_by_doctors_only_by_default(self):
        from apps.identity.rbac_manifests import ROLES
        holders = [role for role in ROLES if permissions_for_role(role) & {"emergency.mlc_read", "emergency.mlc_write"}]
        self.assertEqual(holders, ["Doctor"])


LAMA = {"summary": "Family wants to go home.", "risks_explained": True, "signed_by_name": "Synthetic Relative",
        "signed_by_relation": "Brother"}


class RegistrationTests(EmergencyBase, TestCase):
    def test_known_patient_gets_a_numbered_er_encounter_and_an_unpriced_charge(self):
        patient = self.patient()
        first = self.call(self.desk, "post", "visits/", {"patient_id": patient.pk, "complaint": "Fall"}, expect=201)
        second = self.visit(self.patient("Other Example Rai"))
        year = bs_year(timezone.now())
        self.assertEqual((first["number"], second.encounter.number), (f"ER-{year}-0000001", f"ER-{year}-0000002"))
        encounter = EmergencyVisit.objects.get(pk=first["id"]).encounter
        self.assertEqual((encounter.encounter_type, encounter.practitioner, encounter.status, encounter.department),
                         ("ER", None, "open", self.er))
        charge = PendingCharge.objects.get(source_id=first["id"])
        self.assertEqual((charge.service_code, charge.quantity, charge.unit_price, charge.patient),
                         ("ER-REGISTRATION", Decimal("1"), None, patient))

    def test_refused_registration_leaves_no_gap_and_no_patient(self):
        patient = self.patient()
        self.visit(patient)
        before = Patient.objects.count()
        detail = self.call(self.nurse, "post", "visits/", {"patient_id": patient.pk, "complaint": "x"}, expect=409)
        self.assertIn("already has an open", detail["detail"])
        self.er.is_active = False
        self.er.save()
        body = {"unknown": {"sex": "M"}, "complaint": "x"}
        self.assertIn("Emergency setup", self.call(self.nurse, "post", "visits/", body, expect=400)["detail"])
        self.assertEqual(Patient.objects.count(), before)
        self.er.is_active = True
        self.er.save()
        self.assertTrue(self.call(self.nurse, "post", "visits/", body, expect=201)["number"].endswith("0000002"))

    def test_two_unknown_patients_are_never_treated_as_duplicates(self):
        body = {"unknown": {"sex": "M"}, "complaint": "Unconscious", "identifying_marks": "Blue jacket"}
        rows = [self.call(self.nurse, "post", "visits/", body, expect=201) for _ in range(2)]
        self.assertNotEqual(rows[0]["patient_uhid"], rows[1]["patient_uhid"])
        patient = Patient.objects.get(uhid=rows[0]["patient_uhid"])
        self.assertEqual((patient.status, patient.dob), ("unknown", None))
        self.assertIn(patient.uhid, patient.name)
        self.assertTrue(self.call(self.nurse, "get", f"visits/{rows[0]['id']}/")["is_unknown"])

    def test_new_named_patient_needs_registration_write_and_finds_duplicates(self):
        body = {"new_patient": {"name": "Newcomer Example", "sex": "F", "dob": "1990-05-01", "phone": "9800000001"},
                "complaint": "Fever"}
        self.call(self.nurse, "post", "visits/", body, expect=403)
        self.call(self.desk, "post", "visits/", body, expect=201)
        detail = self.call(self.desk, "post", "visits/", body, expect=409)["detail"]
        self.assertIn("already registered", detail)
        body["new_patient"].update(name="Someone Else", phone="12")
        self.call(self.desk, "post", "visits/", body, expect=400)

    def test_input_must_name_exactly_one_kind_of_patient(self):
        for body in ({"complaint": "x"}, {"complaint": "x", "unknown": {"sex": "M"}, "patient_id": str(uuid4())},
                     {"unknown": {"sex": "M"}, "complaint": " "}):
            self.call(self.nurse, "post", "visits/", body, expect=400)

    def test_restricted_merged_deceased_and_foreign_patients_cannot_be_registered(self):
        kept, other_facility = self.patient(), Facility.objects.create(code="E05", name="Branch", group_code="E05", tenant=self.tenant)
        restricted, merged, dead = (self.patient(f"{word} Example") for word in ("Alpha", "Beta", "Gamma"))
        Patient.objects.filter(pk=restricted.pk).update(is_restricted=True)
        Patient.objects.filter(pk=merged.pk).update(status="merged", merged_into=kept)
        Patient.objects.filter(pk=dead.pk).update(status="deceased")
        for patient, code in ((restricted, 404), (merged, 404), (self.patient("Delta", other_facility), 404), (dead, 400)):
            self.call(self.nurse, "post", "visits/", {"patient_id": patient.pk, "complaint": "x"}, expect=code)
        self.assertEqual(EmergencyVisit.objects.count(), 0)

    def test_database_refuses_a_second_open_visit_and_a_sourceless_opd_encounter(self):
        visit = self.visit()
        for encounter_type, practitioner in (("OP", PractitionerProfile.objects.get(staff__user=self.doctor)), ("OP", None)):
            with self.assertRaises(IntegrityError), transaction.atomic():
                Encounter.objects.create(
                    facility=self.facility, department=self.er, patient=visit.patient, practitioner=practitioner,
                    encounter_type=encounter_type, number="X-1", bs_year=2083, opened_at=timezone.now())
        encounter = emr.open_direct_encounter(
            facility=self.facility, department=self.er, patient=visit.patient, encounter_type="ER")
        with self.assertRaises(IntegrityError), transaction.atomic():
            EmergencyVisit.objects.create(
                facility=self.facility, encounter=encounter, patient=visit.patient, complaint="x", arrived_at=timezone.now())
        with self.assertRaises(emr.EncounterError):
            emr.open_direct_encounter(facility=self.facility, department=self.er, patient=visit.patient, encounter_type="OP")


class BoardAndTriageTests(EmergencyBase, TestCase):
    def test_level_is_chosen_by_staff_and_history_is_append_only(self):
        visit = self.visit()
        path = f"visits/{visit.pk}/triage/"
        for level in (0, 6, None):
            self.call(self.nurse, "post", path, {"level": level}, expect=400)
        self.call(self.nurse, "post", path, {"level": 4})
        self.assertIn("reason", self.call(self.doctor, "post", path, {"level": 2}, expect=400)["detail"])
        data = self.call(self.doctor, "post", path, {"level": 2, "note": "Worse"})
        self.assertEqual((data["level"], [row["level"] for row in data["triage_history"]]), (2, [2, 4]))
        self.assertEqual(data["triage_history"][1]["recorded_by_name"], "Synthetic nurse")
        row = TriageAssessment.objects.first()
        for change in (row.save, row.delete, TriageAssessment.objects.all().delete,
                       lambda: TriageAssessment.objects.update(level=5)):
            with self.assertRaises(AppendOnlyError):
                change()

    def test_board_sorts_by_level_then_longest_wait_with_untriaged_first(self):
        now = timezone.now()
        expected = {}
        for label, level, minutes in (("l3-new", 3, 5), ("l3-old", 3, 50), ("l1", 1, 1), ("none", None, 2), ("l5", 5, 99)):
            visit = self.visit(self.patient(f"Board {label}"), now=now - timedelta(minutes=minutes))
            expected[label] = str(visit.pk)
            if level:
                services.triage(facility=self.facility, visit_id=visit.pk, level=level, user=self.nurse)
        board = self.call(self.nurse, "get", "board/")
        self.assertEqual([row["id"] for row in board["visits"]],
                         [expected[label] for label in ("none", "l1", "l3-old", "l3-new", "l5")])
        self.assertEqual((board["untriaged"], board["counts"]["3"], board["hidden_count"]), (1, 2, 0))

    def test_breach_uses_only_the_facility_target_and_stops_when_a_doctor_takes_the_patient(self):
        visit = self.visit(now=timezone.now() - timedelta(minutes=30))
        services.triage(facility=self.facility, visit_id=visit.pk, level=3, user=self.nurse)
        row = self.call(self.nurse, "get", "board/")["visits"][0]
        self.assertEqual((row["target_minutes"], row["due_at"], row["breached"]), (None, None, False))
        body = {"department_id": self.er.pk, **NO_TARGETS, "target_minutes_3": 20}
        self.assertEqual(self.call(self.admin, "put", "settings/", body)["target_minutes_3"], 20)
        board = self.call(self.nurse, "get", "board/")
        self.assertEqual((board["breached"], board["visits"][0]["breached"]), (1, True))
        self.assertGreaterEqual(board["visits"][0]["waiting_seconds"], 1800)
        self.call(self.doctor, "post", f"visits/{visit.pk}/doctor/", {})
        board = self.call(self.nurse, "get", "board/")
        self.assertEqual((board["breached"], board["visits"][0]["doctor_name"]), (0, "Synthetic doctor"))

    def test_no_target_is_shipped_and_settings_are_checked(self):
        _, facility = onboard_tenant(slug="er-n", name="N", plan_code="growth", facility_code="E07", facility_name="N")
        set_module_enabled(facility, "emergency", True)
        data = self.call(self.staff("adm", "Hospital administrator", facility), "get", "settings/", facility=facility)
        self.assertEqual((data["configured"], data["department"]), (False, None))
        self.assertEqual({data[name] for name in NO_TARGETS}, {None})
        for body in ({"department_id": 999999, **NO_TARGETS}, {"department_id": self.er.pk},
                     {"department_id": self.er.pk, **NO_TARGETS, "target_minutes_1": -1}):
            self.call(self.admin, "put", "settings/", body, expect=400)

    def test_polling_the_board_is_audited_once(self):
        for _ in range(3):
            self.call(self.nurse, "get", "board/")
        self.assertEqual(SecurityAuditEvent.objects.filter(action="emergency.board.viewed").count(), 1)

    def test_restricted_patient_is_counted_but_not_shown(self):
        visit = self.visit()
        services.assign_bed(facility=self.facility, visit_id=visit.pk, bed_id=self.bed1.pk, user=self.nurse)
        visit.patient.is_restricted = True
        visit.patient.save()
        board = self.call(self.nurse, "get", "board/")
        self.assertEqual((board["visits"], board["hidden_count"]), ([], 1))
        bed = self.call(self.nurse, "get", "beds/")[0]
        self.assertEqual((bed["occupied"], bed["patient_name"], bed["visit_id"]), (True, "", None))
        self.call(self.nurse, "get", f"visits/{visit.pk}/", expect=404)

    def test_department_only_staff_need_a_patient_grant(self):
        self.visit()
        nurse = self.staff("er-nurse", "Nurse", department=self.er)
        board = self.call(nurse, "get", "board/", HTTP_X_DEPARTMENT_CODE="ER")
        self.assertEqual((board["visits"], board["hidden_count"]), ([], 1))


class CareTests(EmergencyBase, TestCase):
    def test_nurse_records_vitals_and_the_treating_doctor_uses_the_emr(self):
        visit = self.visit()
        path = f"visits/{visit.pk}/"
        self.call(self.nurse, "post", path + "vitals/", {"pulse": 400}, expect=400)
        self.call(self.nurse, "post", path + "vitals/", {}, expect=400)
        self.call(self.nurse, "post", path + "vitals/", {"pulse": 90}, expect=201)
        self.assertEqual(self.call(self.doctor, "get", path + "vitals/")[0]["recorded_by_name"], "Synthetic nurse")
        self.assertIn("Only a doctor", self.call(self.nurse, "post", path + "doctor/", {}, expect=400)["detail"])
        note = f"/api/v1/emr/encounters/{visit.encounter_id}/note/"
        doctor = self.client_for(self.doctor)
        self.assertEqual(doctor.put(note, {"chief_complaint": "Pain"}, format="json").status_code, 404)
        self.assertTrue(self.call(self.doctor, "post", path + "doctor/", {})["is_my_patient"])
        self.assertEqual(doctor.put(note, {"chief_complaint": "Pain"}, format="json").status_code, 200)
        encounter = doctor.get(f"/api/v1/emr/encounters/{visit.encounter_id}/").data
        self.assertEqual((encounter["source"], encounter["status"]), ("emergency", "in_consultation"))

    def test_the_emr_record_opens_only_for_the_doctor_who_took_the_visit(self):
        visit = self.visit()
        path = f"/api/v1/emr/encounters/{visit.encounter_id}/"
        for user in (self.nurse, self.doctor):
            self.assertIn(self.client_for(user).get(path).status_code, (403, 404))
        services.take_patient(facility=self.facility, visit_id=visit.pk, user=self.doctor)
        response = self.client_for(self.doctor).get(path)
        self.assertEqual((response.status_code, response.data["is_my_visit"]), (200, True))
        for user in (self.nurse, self.other_doctor):
            self.assertIn(self.client_for(user).get(path).status_code, (403, 404))

    def test_handover_needs_a_reason_and_moves_the_clinical_record(self):
        visit = self.visit()
        path, base = f"visits/{visit.pk}/doctor/", f"/api/v1/emr/encounters/{visit.encounter_id}/"
        self.call(self.doctor, "post", path, {})
        first, second = self.client_for(self.doctor), self.client_for(self.other_doctor)
        first.put(base + "note/", {"chief_complaint": "Pain"}, format="json")
        prescription = first.post(base + "prescriptions/", {"items": [{
            "drug_name": "Synthetic medicine", "form": "tablet", "dose": "1", "frequency": "OD",
            "duration_days": 1, "quantity": 1}]}, format="json")
        self.assertEqual(prescription.status_code, 201, prescription.data)
        self.call(self.other_doctor, "post", path, {}, expect=409)
        data = self.call(self.other_doctor, "post", path, {"reason": "Shift change"})
        self.assertEqual([row["doctor_name"] for row in data["doctor_history"]], ["Synthetic doctor2", "Synthetic doctor"])
        self.assertEqual(first.get(base + "note/").status_code, 404)
        signed = second.post(base + "note/sign/", {"version": 1}, format="json")
        self.assertEqual((signed.status_code, signed.data["author_name"]), (200, "Synthetic doctor2"))
        cancelled = second.post(
            f"{base}prescriptions/{prescription.data['id']}/cancel/", {"reason": "Changed"}, format="json")
        self.assertEqual(cancelled.data["status"], "cancelled")


class BedTests(EmergencyBase, TestCase):
    def test_bed_setup(self):
        self.call(self.admin, "post", "beds/", {"code": "B1"}, expect=409)
        bed = self.call(self.admin, "post", "beds/", {"code": "B3", "name": "Window"}, expect=201)
        visit = self.visit()
        self.call(self.nurse, "post", f"visits/{visit.pk}/bed/", {"bed_id": bed["id"]})
        self.call(self.admin, "patch", f"beds/{bed['id']}/", {"is_active": False}, expect=409)
        self.call(self.nurse, "delete", f"visits/{visit.pk}/bed/")
        self.assertFalse(self.call(self.admin, "patch", f"beds/{bed['id']}/", {"is_active": False})["is_active"])
        self.call(self.nurse, "post", f"visits/{visit.pk}/bed/", {"bed_id": bed["id"]}, expect=400)

    def test_occupied_bed_is_refused_and_a_move_frees_the_old_one(self):
        first, second = self.visit(), self.visit(self.patient("Second Example"))
        path = "visits/{}/bed/"
        data = self.call(self.nurse, "post", path.format(first.pk), {"bed_id": self.bed1.pk})
        self.assertEqual(data["bed"]["code"], "B1")
        self.assertIn("occupied", self.call(self.nurse, "post", path.format(second.pk), {"bed_id": self.bed1.pk}, expect=409)["detail"])
        self.call(self.nurse, "post", path.format(first.pk), {"bed_id": self.bed2.pk})
        self.call(self.nurse, "post", path.format(second.pk), {"bed_id": self.bed1.pk})
        self.assertEqual([bed["occupied"] for bed in self.call(self.nurse, "get", "beds/")], [True, True])
        self.call(self.nurse, "delete", path.format(first.pk))
        self.call(self.nurse, "delete", path.format(first.pk), expect=409)
        for clash in ({"visit": first, "bed": self.bed1}, {"visit": second, "bed": self.bed2}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                BedStay.objects.create(facility=self.facility, started_at=timezone.now(), **clash)


class DispositionTests(EmergencyBase, TestCase):
    def seen(self, **changes):
        visit = self.visit(**changes)
        return services.take_patient(facility=self.facility, visit_id=visit.pk, user=self.doctor)

    def close(self, visit, body, user=None, expect=200):
        return self.call(user or self.doctor, "post", f"visits/{visit.pk}/disposition/", body, expect=expect)

    def test_each_outcome_needs_its_own_fields(self):
        visit = self.seen()
        now = timezone.now()
        lama = {"kind": "lama", **LAMA}
        refused = [
            {"kind": "discharge", "summary": " "}, {"kind": "vanish", "summary": "x"},
            {"kind": "admit", "summary": "Needs ward"}, {"kind": "admit", "summary": "x", "department_id": 999999},
            {"kind": "refer", "summary": "No ICU"}, {**lama, "risks_explained": False}, {**lama, "signed_by_name": ""},
            {**lama, "signed_by_relation": ""}, {"kind": "death", "summary": "Unknown cause"},
            {"kind": "death", "summary": "x", "died_at": now + timedelta(hours=1)},
            {"kind": "death", "summary": "x", "died_at": now - timedelta(days=1)},
            {**DISCHARGE, "referred_to": "Elsewhere"},
        ]
        for body in refused:
            with self.subTest(body):
                self.close(visit, body, expect=400)
        self.assertFalse(Disposition.objects.exists())
        visit.refresh_from_db()
        self.assertEqual(visit.status, "open")

    def test_closing_releases_the_bed_charges_observation_and_happens_once(self):
        start = timezone.now() - timedelta(minutes=100)
        visit = self.seen(now=start)
        services.assign_bed(facility=self.facility, visit_id=visit.pk, bed_id=self.bed1.pk, user=self.nurse, now=start)
        services.assign_bed(facility=self.facility, visit_id=visit.pk, bed_id=self.bed2.pk, user=self.nurse,
                            now=start + timedelta(minutes=10))
        data = self.close(visit, {**DISCHARGE, "follow_up": "In 3 days"})
        self.assertEqual((data["status"], data["bed"], data["disposition"]["kind"]), ("closed", None, "discharge"))
        self.assertFalse(BedStay.objects.filter(ended_at__isnull=True).exists())
        encounter = Encounter.objects.get(pk=visit.encounter_id)
        self.assertEqual((encounter.status, encounter.closed_at is not None), ("completed", True))
        charge = PendingCharge.objects.get(source_id=str(visit.pk), charge_key="observation")
        self.assertEqual((charge.quantity, charge.unit_price), (Decimal("2"), None))
        self.close(visit, DISCHARGE, expect=409)
        for path, body in (("triage/", {"level": 1}), ("bed/", {"bed_id": self.bed1.pk}), ("vitals/", {"pulse": 80}),
                           ("doctor/", {})):
            self.call(self.doctor, "post", f"visits/{visit.pk}/{path}", body, expect=409)
        self.visit(visit.patient)  # the patient may come back

    def test_no_observation_charge_without_a_bed(self):
        visit = self.seen()
        self.close(visit, DISCHARGE)
        self.assertEqual(PendingCharge.objects.filter(source_id=str(visit.pk)).count(), 1)

    def test_only_the_treating_doctor_decides_but_a_nurse_may_record_leaving_against_advice(self):
        visit = self.seen()
        for user in (self.nurse, self.other_doctor):
            self.assertIn("treating doctor", self.close(visit, DISCHARGE, user=user, expect=400)["detail"])
        unseen = self.visit(self.patient("Second Example"))
        self.close(unseen, DISCHARGE, expect=400)
        self.assertEqual(self.close(unseen, {"kind": "lama", **LAMA}, user=self.nurse)["disposition"]["signed_by_relation"], "Brother")

    def test_admission_is_only_a_request_and_can_be_cancelled(self):
        visit = self.seen()
        data = self.close(visit, {"kind": "admit", "summary": "Needs ward care", "department_id": self.ward.pk})
        self.assertEqual((data["admission_request"]["status"], data["admission_request"]["department_name"]), ("pending", "Medicine"))
        listed = self.call(self.nurse, "get", "admission-requests/")
        self.assertEqual([row["visit_number"] for row in listed], [visit.encounter.number])
        path = f"admission-requests/{listed[0]['id']}/cancel/"
        self.call(self.nurse, "post", path, {"reason": "x"}, expect=400)
        self.call(self.doctor, "post", path, {}, expect=400)
        self.assertEqual(self.call(self.doctor, "post", path, {"reason": "Went home"})["status"], "cancelled")
        self.call(self.doctor, "post", path, {"reason": "Again"}, expect=409)
        self.assertEqual(self.call(self.nurse, "get", "admission-requests/"), [])

    def test_referral(self):
        data = self.close(self.seen(), {"kind": "refer", "summary": "No ICU bed", "referred_to": "Synthetic Hospital"})
        self.assertEqual(data["disposition"]["referred_to"], "Synthetic Hospital")

    def test_death_marks_a_known_patient_deceased_and_blocks_a_new_visit(self):
        visit = self.seen()
        self.close(visit, {"kind": "death", "summary": "Cardiac arrest", "died_at": timezone.now()})
        self.assertEqual(Patient.objects.get(pk=visit.patient_id).status, "deceased")
        self.call(self.nurse, "post", "visits/", {"patient_id": visit.patient_id, "complaint": "x"}, expect=400)

    def test_brought_dead_may_have_died_before_arrival(self):
        data = self.close(self.seen(), {"kind": "death", "summary": "Brought dead", "brought_dead": True,
                                        "died_at": timezone.now() - timedelta(hours=3)})
        self.assertTrue(data["disposition"]["brought_dead"])


class IdentificationTests(EmergencyBase, TestCase):
    def unknown_visit(self):
        return services.register_arrival(
            facility=self.facility, user=self.nurse, unknown={"sex": "M"}, complaint="Unconscious")

    def correct(self, patient, changes):
        cache.clear()  # the correction endpoint is throttled
        client, url = self.client_for(self.admin), f"/api/v1/patients/{patient.pk}/"
        body = {"changes": changes, "reason": "Family identified the patient"}
        preview = client.post(url + "correction-preview/", body, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        response = client.patch(url, body | {"confirmation": preview.data["confirmation"], "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        patient.refresh_from_db()
        return patient, preview.data

    def test_correction_identifies_the_patient_once_name_and_birth_date_are_known(self):
        visit = self.unknown_visit()
        patient, preview = self.correct(visit.patient, {"sex": "O"})
        self.assertEqual(patient.status, "unknown")
        self.assertTrue(any("identified" in item for item in preview["dependencies"]))
        patient, _ = self.correct(patient, {"name": "Found Example"})
        self.assertEqual(patient.status, "unknown")
        patient, _ = self.correct(patient, {"dob": "1980-01-01"})
        self.assertEqual(patient.status, "active")
        self.assertEqual(self.call(self.nurse, "get", f"visits/{visit.pk}/")["patient"]["name"], "Found Example")

    def test_unknown_patient_who_died_becomes_deceased_when_identified(self):
        visit = self.unknown_visit()
        services.take_patient(facility=self.facility, visit_id=visit.pk, user=self.doctor)
        services.close_visit(facility=self.facility, visit_id=visit.pk, user=self.doctor, kind="death",
                             data={"summary": "Trauma", "died_at": timezone.now()})
        patient = Patient.objects.get(pk=visit.patient_id)
        self.assertEqual(patient.status, "unknown")
        with self.assertRaises(services.EmergencyError):
            self.visit(patient)
        patient, _ = self.correct(patient, {"name": "Found Example", "dob": "1980-01-01"})
        self.assertEqual(patient.status, "deceased")

    def test_open_visit_and_pending_admission_block_a_merge(self):
        visit, on_file = self.visit(self.patient("Duplicate Example")), self.patient()

        def blockers():
            with transaction.atomic():
                state, summary = merge_services.inspect_pair(visit.patient, on_file, self.facility)
                merge_services.digest(state)
                return summary["blockers"]

        unbilled = "Charges are waiting to be billed. Bill or cancel them first."
        self.assertEqual(blockers(), ["An open emergency visit exists.", unbilled])
        services.take_patient(facility=self.facility, visit_id=visit.pk, user=self.doctor)
        services.close_visit(facility=self.facility, visit_id=visit.pk, user=self.doctor, kind="admit",
                             data={"summary": "Ward", "department": self.ward})
        self.assertEqual(blockers(), ["A pending admission request exists.", unbilled])
        services.cancel_admission_request(
            facility=self.facility, request_id=AdmissionRequest.objects.get().pk, reason="Merged", user=self.doctor)
        self.assertEqual(blockers(), [unbilled])
        for charge in PendingCharge.objects.all():
            cancel_charge(facility=self.facility, charge_id=charge.pk, reason="Not billed", actor=self.admin)
        self.assertEqual(blockers(), [])


class MedicoLegalTests(EmergencyBase, TestCase):
    def setUp(self):
        super().setUp()
        self.er_visit = self.visit()
        self.path = f"visits/{self.er_visit.pk}/mlc/"

    def test_versions_then_lock_then_only_addenda(self):
        self.assertIsNone(self.call(self.doctor, "get", self.path)["case"])
        self.call(self.doctor, "post", self.path + "lock/", {"version": 1}, expect=409)
        case = self.call(self.doctor, "put", self.path, CASE)["case"]
        self.assertEqual((case["number"], case["version"]), (f"MLC-{bs_year(timezone.now())}-0000001", 1))
        self.call(self.doctor, "put", self.path, CASE, expect=409)
        case = self.call(self.doctor, "put", self.path, {**CASE, "version": 1, "injuries": "Bruise"})["case"]
        self.assertEqual([(row["version"], row["injuries"]) for row in case["versions"]], [(2, "Bruise"), (1, "")])
        self.call(self.doctor, "post", self.path + "addenda/", {"text": "Early"}, expect=409)
        self.call(self.doctor, "post", self.path + "lock/", {"version": 1}, expect=409)
        self.assertTrue(self.call(self.doctor, "post", self.path + "lock/", {"version": 2})["case"]["locked_at"])
        self.call(self.doctor, "put", self.path, {**CASE, "version": 2}, expect=409)
        self.call(self.doctor, "post", self.path + "lock/", {"version": 2}, expect=409)
        self.call(self.doctor, "post", self.path + "addenda/", {"text": " "}, expect=400)
        case = self.call(self.doctor, "post", self.path + "addenda/", {"text": "Police visited"})["case"]
        self.assertEqual(([row["text"] for row in case["addenda"]], case["version"]), (["Police visited"], 2))
        with self.assertRaises(AppendOnlyError):
            MedicoLegalVersion.objects.first().delete()

    def test_required_details(self):
        later = timezone.now() + timedelta(hours=2)
        for change in ({"description": " "}, {"incident_type": "other-thing"}, {"incident_at": later},
                       {"police_informed_at": timezone.now()}):
            self.call(self.doctor, "put", self.path, {**CASE, **change}, expect=400)
        self.assertFalse(MedicoLegalCase.objects.exists())

    def test_nobody_else_can_tell_that_a_case_exists(self):
        other = self.visit(self.patient("Second Example"))

        def seen_by_nurse():
            """Everything a nurse can fetch, with the parts that differ between two visits removed."""
            pages = [self.call(self.nurse, "get", path) for path in ("board/", "visits/", "beds/", f"visits/{self.er_visit.pk}/")]
            pages.append(self.client_for(self.nurse).get(f"/api/v1/patients/{self.er_visit.patient_id}/").data)
            pages[0].pop("now")
            for row in [*pages[0]["visits"], *pages[1], pages[3]]:
                row.pop("waiting_seconds")
            return str(pages)

        before = seen_by_nurse()
        self.call(self.doctor, "put", self.path, CASE)
        self.assertEqual(seen_by_nurse(), before)
        for method, suffix, body in (("get", "", None), ("put", "", CASE), ("post", "lock/", {"version": 1}),
                                     ("post", "addenda/", {"text": "x"})):
            answers = [self.call(self.nurse, method, f"visits/{visit}/mlc/{suffix}", body, expect=403)
                       for visit in (self.er_visit.pk, other.pk, uuid4())]
            self.assertEqual(answers[0], answers[1])
            self.assertEqual(answers[0], answers[2])

    def test_writing_needs_the_read_permission_too(self):
        RolePermission.objects.filter(group__name="Doctor", permission__code="emergency.mlc_read").delete()
        self.call(self.doctor, "put", self.path, CASE, expect=403)

    def test_every_view_and_change_is_audited_without_patient_data(self):
        self.call(self.doctor, "get", self.path)
        self.call(self.doctor, "put", self.path, CASE)
        self.call(self.doctor, "get", self.path)
        self.call(self.doctor, "post", self.path + "lock/", {"version": 1})
        self.call(self.doctor, "post", self.path + "addenda/", {"text": "SECRET-ADDENDUM"})
        events = list(SecurityAuditEvent.objects.filter(action__startswith="emergency.mlc.").order_by("pk"))
        self.assertEqual([event.action.rsplit(".", 1)[1] for event in events],
                         ["viewed", "saved", "viewed", "locked", "addendum_added"])
        self.assertEqual({event.actor_id for event in events}, {self.doctor.pk})
        text = " ".join(f"{event.resource_id} {event.metadata}" for event in events)
        for secret in ("SECRET", str(self.er_visit.pk), str(self.er_visit.patient_id), self.er_visit.encounter.number):
            self.assertNotIn(secret, text)

    def test_case_can_be_written_after_the_visit_closed(self):
        services.close_visit(facility=self.facility, visit_id=self.er_visit.pk, user=self.nurse, kind="lama", data=LAMA)
        self.call(self.doctor, "put", self.path, CASE)


class IsolationTests(EmergencyBase, TestCase):
    def fill(self):
        """One row in every emergency table."""
        visit = self.visit()
        services.triage(facility=self.facility, visit_id=visit.pk, level=2, user=self.nurse)
        services.assign_bed(facility=self.facility, visit_id=visit.pk, bed_id=self.bed1.pk, user=self.nurse)
        services.take_patient(facility=self.facility, visit_id=visit.pk, user=self.doctor)
        services.save_case(facility=self.facility, visit_id=visit.pk, expected_version=0, user=self.doctor,
                           fields={"incident_type": "fall", "description": "Fell"})
        services.lock_case(facility=self.facility, visit_id=visit.pk, expected_version=1, user=self.doctor)
        services.add_case_addendum(facility=self.facility, visit_id=visit.pk, text="More", user=self.doctor)
        services.close_visit(facility=self.facility, visit_id=visit.pk, user=self.doctor, kind="admit",
                             data={"summary": "Ward", "department": self.ward})
        return visit

    def assert_isolated(self, facility):
        visit = self.fill()
        doctor = self.staff("doc", "Doctor", facility)
        admin = self.staff("adm", "Hospital administrator", facility)
        for path in ("visits/", "admission-requests/", "beds/"):
            self.assertEqual(self.call(doctor, "get", path, facility=facility), [])
        self.assertEqual(self.call(doctor, "get", "board/", facility=facility)["hidden_count"], 0)
        self.assertFalse(self.call(doctor, "get", "settings/", facility=facility)["configured"])
        for path in ("", "vitals/", "mlc/"):
            self.call(doctor, "get", f"visits/{visit.pk}/{path}", expect=404, facility=facility)
        writes = [("triage/", {"level": 1}), ("vitals/", {"pulse": 80}), ("doctor/", {}), ("bed/", {"bed_id": self.bed1.pk}),
                  ("disposition/", DISCHARGE), ("mlc/lock/", {"version": 1}), ("mlc/addenda/", {"text": "x"})]
        for path, body in writes:
            self.call(doctor, "post", f"visits/{visit.pk}/{path}", body, expect=404, facility=facility)
        self.call(doctor, "put", f"visits/{visit.pk}/mlc/", CASE, expect=404, facility=facility)
        self.call(doctor, "post", f"admission-requests/{AdmissionRequest.objects.get().pk}/cancel/", {"reason": "x"},
                  expect=404, facility=facility)
        self.call(admin, "patch", f"beds/{self.bed1.pk}/", {"name": "x"}, expect=404, facility=facility)
        self.call(admin, "put", "settings/", {"department_id": self.er.pk, **NO_TARGETS}, expect=400, facility=facility)
        # A user of one facility cannot simply name another in the header.
        self.assertEqual(self.client_for(self.nurse, facility).get(API + "board/").status_code, 403)

    def test_other_facility_of_the_same_group(self):
        facility = Facility.objects.create(code="E05", name="Branch", group_code="E05", tenant=self.tenant)
        ensure_facility_modules(facility)
        set_module_enabled(facility, "emergency", True)
        self.assert_isolated(facility)

    def test_other_tenant(self):
        _, facility = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        set_module_enabled(facility, "emergency", True)
        self.assert_isolated(facility)

    def test_bed_and_department_of_another_facility_are_refused(self):
        _, facility = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        bed = EmergencyBed.objects.create(facility=facility, code="Z1")
        visit = self.visit()
        self.call(self.nurse, "post", f"visits/{visit.pk}/bed/", {"bed_id": bed.pk}, expect=400)

    def test_manager_and_database_policy_hide_every_table_from_other_tenants(self):
        self.fill()
        other, _ = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        with tenant_context(other):
            self.assertEqual((EmergencyVisit.objects.count(), EmergencySettings.objects.count()), (0, 0))
        from django.apps import apps
        tables = [model._meta.db_table for model in apps.get_app_config("emergency").get_models()]
        self.assertEqual(len(tables), 11)
        with transaction.atomic(), connection.cursor() as cursor:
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
            cursor.execute("SELECT set_config('app.current_tenant_id', '', true)")


class CancelledVisitTests(EmergencyBase, TestCase):
    def cancel(self, visit, user=None, expect=200, reason="Registered twice"):
        return self.call(user or self.desk, "post", f"visits/{visit.pk}/cancel/", {"reason": reason}, expect=expect)

    def test_a_mistaken_registration_is_cancelled_with_its_charge(self):
        visit = self.visit()
        self.cancel(visit, user=self.cashier, expect=403)
        self.cancel(visit, reason=" ", expect=400)
        self.assertEqual(self.cancel(visit)["status"], "cancelled")
        visit.refresh_from_db()
        charge = PendingCharge.objects.get()
        self.assertEqual((visit.cancel_reason, visit.encounter.status, charge.status), ("Registered twice", "cancelled", "cancelled"))
        self.assertIn("already cancelled", self.cancel(visit, expect=409)["detail"])
        self.assertEqual(self.call(self.nurse, "get", "board/")["visits"], [])
        self.assertEqual(self.call(self.nurse, "get", f"visits/{visit.pk}/")["cancel_reason"], "Registered twice")
        event = SecurityAuditEvent.objects.get(action="emergency.visit.cancelled")
        self.assertEqual((event.actor, event.metadata), (self.desk, {}))
        self.assertTrue(self.visit(visit.patient).encounter.number.endswith("0000002"))

    def test_not_after_anything_is_recorded_and_the_answer_never_names_a_medico_legal_case(self):
        scope = {"facility": self.facility}

        def vitals(visit):
            services.record_vitals(visit_id=visit.pk, values={"pulse": 80}, user=self.nurse, **scope)

        care = {
            "triage": lambda v: services.triage(visit_id=v.pk, level=3, user=self.nurse, **scope), "vitals": vitals,
            "bed": lambda v: services.assign_bed(visit_id=v.pk, bed_id=self.bed1.pk, user=self.nurse, **scope),
            "doctor": lambda v: services.take_patient(visit_id=v.pk, user=self.doctor, **scope),
            "mlc": lambda v: services.save_case(visit_id=v.pk, expected_version=0, user=self.doctor,
                                                fields={"incident_type": "fall", "description": "Fell"}, **scope),
        }
        answers = set()
        for name, record in care.items():
            with self.subTest(name):
                visit = self.visit(self.patient(f"Care {name}"))
                record(visit)
                response = self.client_for(self.desk).post(f"{API}visits/{visit.pk}/cancel/", {"reason": "x"}, format="json")
                self.assertEqual(response.status_code, 409, response.data)
                answers.add(response.data["detail"])
        self.assertEqual(len(answers), 1)
        self.assertFalse(EmergencyVisit.objects.filter(status="cancelled").exists())

    def test_a_billed_registration_and_another_facility(self):
        visit = self.visit()
        other = Facility.objects.create(code="E05", name="Branch", group_code="E05", tenant=self.tenant)
        ensure_facility_modules(other)
        set_module_enabled(other, "emergency", True)
        desk = self.staff("d", "Front office", other)
        self.call(desk, "post", f"visits/{visit.pk}/cancel/", {"reason": "x"}, expect=404, facility=other)
        mark_billed(facility=self.facility, charge_id=PendingCharge.objects.get().pk, reference="INV-1")
        self.assertIn("already billed", self.cancel(visit, expect=400)["detail"])
        visit.refresh_from_db()
        self.assertEqual(visit.status, "open")
