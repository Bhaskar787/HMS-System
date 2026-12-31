"""Beds, admission, transfer, discharge, clearance and gate pass."""
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.utils import timezone

from apps.charges.models import PendingCharge
from apps.charges.services import cancel_charge
from apps.core.errors import AppendOnlyError, ModuleLockedError
from apps.core.models import Facility, SecurityAuditEvent
from apps.core.modules import ensure_facility_modules, is_module_enabled, set_module_enabled
from apps.core.tenant_context import tenant_context
from apps.core.tenants import onboard_tenant
from apps.emergency import services as emergency
from apps.emergency.models import AdmissionRequest, EmergencyVisit
from apps.emr import services as emr
from apps.emr.bsdate import bs_year
from apps.emr.models import Encounter
from apps.emr.selectors import encounter_for_walk_in_ticket
from apps.emr.tests import WalkInEncounterBase
from apps.ipd import discharge, nursing, selectors, services
from apps.ipd.models import (
    Admission, AdmissionParticulars, Bed, BedChargeRule, BedEvent, BedReservation, BedStay, Discharge, GatePass, MedicationOrder,
    SummaryVersion,
)
from apps.ipd.tests_base import SUMMARY, IpdBase
from apps.patients import merge_services
from apps.patients.models import Patient

LAMA = {"kind": "lama", "note": "Family decision", "risks_explained": True, "signed_by_name": "Relative",
        "signed_by_relation": "Brother"}


class AccessTests(IpdBase, TestCase):
    def endpoints(self):
        one, bed, x = f"admissions/{self.admit().pk}/", f"beds/{self.b.pk}/", uuid4()
        order = f"orders/{x}/"
        ipd = [  # method, path, a role that may call it, a role that may not
            ("get", "setup/", self.desk, self.cashier), ("put", "setup/", self.admin, self.nurse),
            *[row for kind in ("wards", "rooms", "bed-classes", "beds", "checklist-items") for row in (
                ("post", f"{kind}/", self.admin, self.nurse), ("patch", f"{kind}/{x}/", self.admin, self.nurse))],
            ("get", "board/", self.desk, self.cashier), ("post", bed + "state/", self.nurse, self.desk),
            ("post", bed + "reservation/", self.desk, self.cashier), ("delete", bed + "reservation/", self.desk, self.cashier),
            ("get", bed + "history/", self.nurse, self.desk),
            ("get", "admission-requests/", self.desk, self.cashier), ("get", f"patients/{x}/admit-options/", self.desk, self.cashier),
            ("get", "admissions/", self.desk, self.cashier), ("post", "admissions/", self.desk, self.cashier),
            ("get", one, self.nurse, self.desk), ("get", one + "particulars/", self.desk, self.cashier),
            ("post", one + "particulars/", self.desk, self.cashier), ("post", one + "cancel/", self.desk, self.cashier),
            ("post", one + "transfer/", self.nurse, self.desk), ("post", one + "doctor/", self.doctor, self.desk),
            ("get", one + "rounds/", self.nurse, self.desk), ("post", one + "rounds/", self.doctor, self.desk),
            ("get", one + "checklist/", self.nurse, self.desk), ("post", one + "checklist/", self.nurse, self.desk),
            ("get", one + "summary/", self.nurse, self.desk), ("put", one + "summary/", self.doctor, self.desk),
            ("post", one + "summary/sign/", self.doctor, self.desk), ("post", one + "summary/addenda/", self.doctor, self.desk),
            ("post", one + "discharge/", self.doctor, self.desk), ("get", "leaving/", self.cashier, self.staff("lab", "Lab technologist")),
            ("post", one + "clearance/", self.admin, self.cashier), ("post", one + "gate-pass/", self.desk, self.cashier),
        ]
        ward = [
            ("get", "worklist/", self.nurse, self.desk), ("get", "drug-items/", self.doctor, self.staff("pharm", "Pharmacist")),
            ("get", "handovers/", self.nurse, self.desk), ("post", "handovers/", self.nurse, self.doctor),
            ("post", f"handovers/{x}/acknowledge/", self.nurse, self.doctor),
            ("get", one + "notes/", self.doctor, self.desk), ("post", one + "notes/", self.nurse, self.doctor),
            ("get", one + "vitals/", self.nurse, self.desk), ("post", one + "vitals/", self.nurse, self.doctor),
            ("get", one + "fluids/", self.nurse, self.desk), ("post", one + "fluids/", self.nurse, self.doctor),
            ("get", one + "mar/", self.nurse, self.desk), ("post", one + "orders/", self.doctor, self.desk),
            ("post", order + "stop/", self.doctor, self.desk), ("post", order + "doses/", self.nurse, self.doctor),
        ]
        return [(m, f"/api/v1/ipd/{p}", yes, no) for m, p, yes, no in ipd] + \
               [(m, f"/api/v1/nursing/{p}", yes, no) for m, p, yes, no in ward]

    def status(self, user, method, path):
        return getattr(self.client_for(user), method)(path, None if method == "get" else {}, format="json").status_code

    def test_every_endpoint_is_listed_and_needs_its_permission(self):
        from apps.ipd import nursing_urls, urls
        rows = self.endpoints()
        views = [(route, method) for module in (urls, nursing_urls) for route in module.urlpatterns
                 for method in ("get", "post", "put", "patch", "delete") if hasattr(route.callback.view_class, method)
                 and method in route.callback.view_class.http_method_names]
        self.assertEqual(len(rows), len(views))
        for method, path, allowed, denied in rows:
            with self.subTest(f"{method} {path}"):
                self.assertEqual(self.status(denied, method, path), 403)
                self.assertNotIn(self.status(allowed, method, path), (401, 403, 405, 500))

    def test_every_endpoint_is_closed_when_its_module_is_off(self):
        rows = self.endpoints()
        Admission.objects.update(status="discharged", closed_at=timezone.now())
        set_module_enabled(self.facility, "nursing", False)
        for method, path, allowed, _ in rows:
            if "/nursing/" in path:
                self.assertEqual(self.status(allowed, method, path), 403, path)
        set_module_enabled(self.facility, "nursing", True)
        set_module_enabled(self.facility, "ipd", False)
        for method, path, allowed, _ in rows:
            with self.subTest(f"{method} {path}"):
                self.assertEqual(self.status(allowed, method, path), 403)

    def test_modules_are_off_by_default_and_need_a_plan_with_phase_two(self):
        _, growth = onboard_tenant(slug="i-2", name="P2", plan_code="growth", facility_code="I09", facility_name="P2")
        _, starter = onboard_tenant(slug="i-1", name="P1", plan_code="starter", facility_code="I08", facility_name="P1")
        for module in ("ipd", "nursing"):
            self.assertFalse(is_module_enabled(growth, module))
            with self.assertRaises(ModuleLockedError):
                set_module_enabled(starter, module, True)

    def test_modules_stay_on_while_patients_need_them(self):
        admission = self.admit()
        self.order(admission)
        for module in ("ipd", "nursing", "emr"):
            with self.assertRaises(ModuleLockedError):
                set_module_enabled(self.facility, module, False)
        self.leave(admission)
        services.reserve_bed(facility=self.facility, bed_id=self.b.pk, patient=self.patient("Second Example"), user=self.desk)
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "ipd", False)
        services.release_bed(facility=self.facility, bed_id=self.b.pk, user=self.desk)
        for module in ("nursing", "ipd"):
            set_module_enabled(self.facility, module, False)
        with self.assertRaisesRegex(services.IpdError, "switched off"):
            self.admit(self.patient("Third Example"), self.b)


class SetupTests(IpdBase, TestCase):
    def test_nobody_is_admitted_until_the_hospital_chooses_how_beds_are_charged(self):
        _, facility = onboard_tenant(slug="i-n", name="N", plan_code="growth", facility_code="I07", facility_name="N")
        set_module_enabled(facility, "ipd", True)
        admin = self.staff("adm", "Hospital administrator", facility)
        data = self.ipd(admin, "get", "setup/", facility=facility)
        self.assertEqual((data["charge_rule"], data["bed_classes"], data["wards"], data["checklist"]), (None, [], [], []))
        with self.assertRaisesRegex(services.IpdError, "Inpatient setup"):
            self.admit(self.patient(facility=facility), facility=facility)
        for body in ({}, {"unit": "day_cutoff"}, {"unit": "day_cutoff", "move_rule": "last"}, {"unit": "week", "move_rule": "last"},
                     {"unit": "hour", "cutoff_hour": 5, "move_rule": "last"},
                     {"unit": "day_cutoff", "cutoff_hour": 24, "move_rule": "last"}):
            self.ipd(admin, "put", "setup/", body, expect=400, facility=facility)
        data = self.ipd(admin, "put", "setup/", {"unit": "day_24h", "move_rule": "first"}, facility=facility)
        self.assertEqual(data["charge_rule"]["unit"], "day_24h")

    def test_wards_rooms_beds_and_classes(self):
        ward = self.ipd(self.admin, "post", "wards/", {"code": "SUR", "name": "Surgery"}, expect=201)
        room = self.ipd(self.admin, "post", "rooms/", {"ward_id": ward["id"], "code": "S1"}, expect=201)
        body = {"room_id": room["id"], "bed_class_id": self.general.pk, "code": "1"}
        bed = self.ipd(self.admin, "post", "beds/", body, expect=201)
        self.assertEqual(self.state(Bed(pk=bed["id"])), "available")
        self.ipd(self.admin, "post", "beds/", body, expect=409)
        self.ipd(self.admin, "post", "wards/", {"code": "SUR", "name": "Again"}, expect=409)
        self.ipd(self.admin, "post", "wards/", {"code": " ", "name": "x"}, expect=400)
        self.ipd(self.admin, "post", "beds/", {**body, "room_id": uuid4()}, expect=400)
        self.assertEqual(self.ipd(self.admin, "patch", f"wards/{ward['id']}/", {"name": "Surgical"})["name"], "Surgical")
        self.ipd(self.admin, "patch", f"bed-classes/{self.general.pk}/", {"is_active": False}, expect=409)
        self.ipd(self.admin, "patch", f"beds/{bed['id']}/", {"is_active": False})
        admission = self.admit()
        for change in ({"is_active": False}, {"bed_class_id": self.cabin.pk}):
            self.ipd(self.admin, "patch", f"beds/{self.a.pk}/", change, expect=409)
        with self.assertRaisesRegex(services.IpdError, "out of use"):
            services.transfer(facility=self.facility, admission_id=admission.pk, bed_id=Bed.objects.get(pk=bed["id"]).pk,
                              reason="x", user=self.nurse)


class BedTests(IpdBase, TestCase):
    def act(self, bed, action, reason="", expect=200, user=None):
        return self.ipd(user or self.nurse, "post", f"beds/{bed.pk}/state/", {"action": action, "reason": reason}, expect=expect)

    def test_a_bed_goes_round_its_states_and_every_change_is_kept(self):
        patient = self.patient()
        self.ipd(self.desk, "post", f"beds/{self.a.pk}/reservation/", {"patient_id": patient.pk, "note": "Coming at noon"})
        self.assertEqual(self.state(self.a), "reserved")
        admission = self.admit(patient)
        self.assertEqual((self.state(self.a), BedReservation.objects.get().status), ("occupied", "used"))
        for action in ("cleaned", "block", "unblock"):
            self.act(self.a, action, "x", expect=409)
        self.leave(admission)
        self.assertEqual(self.state(self.a), "vacated")
        with self.assertRaisesRegex(services.IpdConflict, "needs cleaning"):
            self.admit(self.patient("Next Example"))
        self.act(self.a, "cleaned")
        self.act(self.a, "block", " ", expect=400)
        self.assertEqual(self.act(self.a, "block", "Broken rail")["blocked_reason"], "Broken rail")
        self.act(self.a, "cleaned", expect=409)
        self.act(self.a, "unblock")
        steps = [(row["from_status"], row["to_status"]) for row in self.ipd(self.nurse, "get", f"beds/{self.a.pk}/history/")][::-1]
        self.assertEqual(steps, [("available", "reserved"), ("reserved", "occupied"), ("occupied", "vacated"),
                                 ("vacated", "available"), ("available", "blocked"), ("blocked", "available")])
        self.assertEqual(SecurityAuditEvent.objects.filter(action="ipd.bed.status_changed").count(), 6)
        for change in (BedEvent.objects.first().delete, lambda: BedEvent.objects.update(reason="x")):
            with self.assertRaises(AppendOnlyError):
                change()

    def test_a_reserved_bed_is_only_for_its_patient(self):
        patient = self.patient()
        path = f"beds/{self.a.pk}/reservation/"
        self.ipd(self.desk, "post", path, {"patient_id": patient.pk})
        self.ipd(self.desk, "post", path, {"patient_id": self.patient("Second Example").pk}, expect=409)
        self.ipd(self.desk, "post", f"beds/{self.b.pk}/reservation/", {"patient_id": patient.pk}, expect=409)
        with self.assertRaisesRegex(services.IpdConflict, "reserved for another"):
            self.admit(self.patient("Third Example"))
        self.admit(patient, self.b)  # took another bed, so the held one is free again
        self.assertEqual((self.state(self.a), BedReservation.objects.get().status), ("available", "released"))
        self.ipd(self.desk, "delete", path, expect=409)

    def test_board_names_patients_only_to_those_who_may_see_them(self):
        admission = self.admit()
        self.ipd(self.desk, "post", f"beds/{self.b.pk}/reservation/", {"patient_id": self.patient("Held Example").pk})

        def names(user):
            return {row["code"]: (row["status"], row["patient_name"]) for row in self.ipd(user, "get", "board/")}

        self.assertEqual(names(self.nurse)["A"], ("occupied", "Test Example Rai"))
        self.assertEqual(names(self.desk)["B"], ("reserved", "Held Example"))
        self.assertEqual({name for _, name in names(self.admin).values()}, {""})
        Patient.objects.filter(pk=admission.patient_id).update(is_restricted=True)
        self.assertEqual(names(self.nurse)["A"], ("occupied", ""))
        self.ipd(self.nurse, "get", f"admissions/{admission.pk}/", expect=404)

    def test_department_only_staff_need_a_patient_grant(self):
        admission = self.admit()
        nurse = self.staff("med-nurse", "Nurse", department=self.ward)
        self.assertEqual(self.ipd(nurse, "get", "admissions/", HTTP_X_DEPARTMENT_CODE="MED"), [])
        self.ipd(nurse, "get", f"admissions/{admission.pk}/", expect=404, HTTP_X_DEPARTMENT_CODE="MED")

    def test_the_database_refuses_double_occupancy(self):
        first, second = self.admit(), self.admit(self.patient("Second Example"), self.b)
        for clash in ({"admission": second, "bed": self.a}, {"admission": first, "bed": self.c}):
            with self.assertRaises(IntegrityError), transaction.atomic():
                BedStay.objects.create(facility=self.facility, bed_class=self.general, started_at=timezone.now(), **clash)


class AdmissionTests(IpdBase, TestCase):
    def body(self, patient, **changes):
        return {"patient_id": patient.pk, "bed_id": self.a.pk, "department_id": self.ward.pk,
                "doctor_id": self.doctor_profile.pk, "diagnosis": "Fever", **changes}

    def test_direct_admission_opens_the_ip_encounter_and_the_doctors_record(self):
        patient = self.patient()
        data = self.ipd(self.desk, "post", "admissions/", self.body(patient, particulars={
            "attendant_name": "Synthetic Attendant", "consent_treatment": True, "consent_by": "Synthetic Attendant",
            "estimate_amount": "25000.00", "estimate_note": "Five days"}), expect=201)
        self.assertEqual(data["number"], f"IP-{bs_year(timezone.now())}-0000001")
        admission = Admission.objects.get()
        encounter = admission.encounter
        self.assertEqual((encounter.encounter_type, encounter.practitioner, encounter.department),
                         ("IP", self.doctor_profile, self.ward))
        self.assertFalse(PendingCharge.objects.exists())
        detail = self.ipd(self.doctor, "get", f"admissions/{admission.pk}/")
        self.assertEqual((detail["is_my_patient"], detail["bed"]["ward"], detail["source"]), (True, "MED", "direct"))
        response = self.client_for(self.doctor).get(f"/api/v1/emr/encounters/{encounter.pk}/")
        self.assertEqual((response.status_code, response.data["source"]), (200, "inpatient"))
        self.ipd(self.desk, "post", "admissions/", self.body(patient, bed_id=self.b.pk), expect=409)

    def test_refused_admissions_leave_no_gap_and_no_trace(self):
        patient, inactive = self.patient(), self.ward
        self.admit(self.patient("First Example"), self.b)
        for changes, code in (({"bed_id": self.b.pk}, 409), ({"bed_id": uuid4()}, 400), ({"doctor_id": 999999}, 400),
                              ({"department_id": 999999}, 400), ({"diagnosis": " "}, 400), ({"patient_id": uuid4()}, 404),
                              ({"particulars": {"consent_treatment": True}}, 400),
                              ({"particulars": {"consent_estimate": True, "consent_by": "x"}}, 400),
                              ({"particulars": {"estimate_amount": "0"}}, 400), ({"opd_encounter_id": 999999}, 400),
                              ({"admission_request_id": uuid4()}, 400)):
            with self.subTest(changes):
                self.ipd(self.desk, "post", "admissions/", self.body(patient, **changes), expect=code)
        self.assertEqual((Admission.objects.count(), self.state(self.a)), (1, "available"))
        self.assertTrue(self.admit(patient).encounter.number.endswith("0000002"))
        self.assertTrue(inactive.is_active)

    def test_emergency_request_is_accepted_and_linked(self):
        row = self.er_request()
        listed = self.ipd(self.desk, "get", "admission-requests/")
        self.assertEqual([(item["id"], item["reason"]) for item in listed], [(str(row.pk), "Needs a ward")])
        options = self.ipd(self.desk, "get", f"patients/{row.visit.patient_id}/admit-options/")
        self.assertEqual((options["ready"], options["admission_request"]["id"]), (True, str(row.pk)))
        self.assertEqual([item["name"] for item in options["doctors"]], ["Synthetic doctor", "Synthetic doctor2"])
        body = self.body(row.visit.patient)
        self.assertIn("Emergency has asked", self.ipd(self.desk, "post", "admissions/", body, expect=409)["detail"])
        self.ipd(self.desk, "post", "admissions/", {**body, "admission_request_id": row.pk}, expect=201)
        row.refresh_from_db()
        self.assertEqual((row.status, Admission.objects.get().source), ("accepted", "emergency"))
        visit = self.call(self.doctor, "get", f"visits/{row.visit_id}/")
        self.assertEqual(visit["admission_request"]["admission_number"], Admission.objects.get().encounter.number)
        self.assertEqual(self.ipd(self.desk, "get", "admission-requests/"), [])
        self.call(self.doctor, "post", f"admission-requests/{row.pk}/cancel/", {"reason": "x"}, expect=409)

    def test_a_request_cannot_admit_someone_else(self):
        row = self.er_request()
        self.ipd(self.desk, "post", "admissions/", self.body(self.patient("Other Example"), admission_request_id=row.pk), expect=400)
        self.assertEqual(AdmissionRequest.objects.get().status, "pending")

    def test_open_emergency_visit_deceased_and_unknown_patients(self):
        visit = self.visit()
        self.assertIn("still in Emergency", self.ipd(
            self.desk, "post", "admissions/", self.body(visit.patient), expect=409)["detail"])
        dead = self.patient("Gone Example")
        Patient.objects.filter(pk=dead.pk).update(status="deceased")
        self.ipd(self.desk, "post", "admissions/", self.body(dead), expect=400)
        self.ipd(self.desk, "post", f"beds/{self.a.pk}/reservation/", {"patient_id": dead.pk}, expect=400)
        unknown = emergency.register_arrival(facility=self.facility, user=self.nurse, unknown={"sex": "M"}, complaint="x").patient
        request = self.er_request_for(unknown)
        self.ipd(self.desk, "post", "admissions/", self.body(unknown, admission_request_id=request.pk), expect=201)

    def er_request_for(self, patient):
        visit = EmergencyVisit.objects.get(patient=patient)
        emergency.take_patient(facility=self.facility, visit_id=visit.pk, user=self.doctor)
        emergency.close_visit(facility=self.facility, visit_id=visit.pk, user=self.doctor, kind="admit",
                              data={"summary": "Ward", "department": self.ward})
        return AdmissionRequest.objects.get(visit=visit)

    def test_attendant_consent_and_estimate_are_versioned(self):
        path = f"admissions/{self.admit().pk}/particulars/"
        self.ipd(self.desk, "post", path, {"attendant_name": "First"}, expect=201)
        self.ipd(self.desk, "post", path, {"attendant_name": "Second", "estimate_amount": "900.50"}, expect=201)
        self.assertEqual([row["attendant_name"] for row in self.ipd(self.nurse, "get", path)], ["Second", "First"])
        with self.assertRaises(AppendOnlyError):
            AdmissionParticulars.objects.first().save()

    def test_cancelling_a_mistaken_admission(self):
        row = self.er_request()
        admission = self.admit(row.visit.patient, admission_request_id=row.pk)
        path = f"admissions/{admission.pk}/cancel/"
        self.ipd(self.desk, "post", path, {}, expect=400)
        self.assertEqual(self.ipd(self.desk, "post", path, {"reason": "Wrong patient"})["status"], "cancelled")
        self.ipd(self.desk, "post", path, {"reason": "Again"}, expect=409)
        row.refresh_from_db()
        self.assertEqual((row.status, self.state(self.a), PendingCharge.objects.filter(source_module="ipd").count()),
                         ("pending", "vacated", 0))
        self.assertEqual(Encounter.objects.get(pk=admission.encounter_id).status, "cancelled")
        again = self.admit(row.visit.patient, self.b, admission_request_id=row.pk)
        self.assertTrue(again.encounter.number.endswith("0000002"))

    def test_an_admission_with_care_recorded_cannot_be_cancelled(self):
        def note(admission):
            services.add_note(facility=self.facility, admission_id=admission.pk, kind="nursing", text="x", user=self.nurse)

        def vitals(admission):
            nursing.record_vitals(facility=self.facility, admission_id=admission.pk, values={"pulse": 80}, user=self.nurse)

        def moved(admission):
            services.transfer(facility=self.facility, admission_id=admission.pk, bed_id=self.c.pk, reason="x", user=self.nurse)

        for index, care in enumerate((note, vitals, self.order, moved)):
            with self.subTest(care.__name__), transaction.atomic():
                admission = self.admit(self.patient(f"Care {'abcd'[index]}"))
                care(admission)
                self.assertIn("already recorded", self.ipd(
                    self.nurse, "post", f"admissions/{admission.pk}/cancel/", {"reason": "x"}, expect=409)["detail"])
                transaction.set_rollback(True)

    def test_open_records_block_a_patient_merge(self):
        patient, on_file = self.patient("Duplicate Example"), self.patient()

        def blockers():
            with transaction.atomic():
                state, summary = merge_services.inspect_pair(patient, on_file, self.facility)
                merge_services.digest(state)
                return summary["blockers"]

        services.reserve_bed(facility=self.facility, bed_id=self.a.pk, patient=patient, user=self.desk)
        self.assertEqual(blockers(), ["A bed is reserved for the patient."])
        admission = self.admit(patient)
        self.assertEqual(blockers(), ["An open admission exists."])
        self.leave(admission)
        unbilled = "Charges are waiting to be billed. Bill or cancel them first."
        waiting = ["A past admission still needs its signed summary or gate pass.", unbilled]
        self.assertEqual(blockers(), waiting)
        self.sign(admission)
        self.assertEqual(blockers(), waiting)
        discharge.approve_settlement(facility=self.facility, admission_id=admission.pk, reason="Paid", user=self.cashier)
        discharge.issue_gate_pass(facility=self.facility, admission_id=admission.pk, released_to="self", user=self.desk)
        self.assertEqual(blockers(), [unbilled])
        for charge in PendingCharge.objects.all():
            cancel_charge(facility=self.facility, charge_id=charge.pk, reason="Not billed", actor=self.admin)
        self.assertEqual(blockers(), [])


class OpdAdmissionTests(WalkInEncounterBase):
    def test_admission_from_an_opd_visit(self):
        for module in ("ipd", "nursing"):
            set_module_enabled(self.facility, module, True)
        visit, user = encounter_for_walk_in_ticket(self.issue(self.sita).pk), self.doctor.staff.user
        scope = {"facility": self.facility, "user": user}
        services.save_charge_rule(unit="hour", move_rule="first", **scope)
        ward = services.save_place(kind="ward", code="W", name="W", **scope)
        room = services.save_place(kind="room", ward_id=ward.pk, code="R", **scope)
        general = services.save_place(kind="bed_class", code="G", name="G", **scope)
        first, second = (services.save_place(kind="bed", room_id=room.pk, bed_class_id=general.pk, code=code, **scope) for code in "12")
        self.assertEqual([row.pk for row in selectors.admission_sources(self.facility, self.sita)["opd_visits"]], [visit.pk])
        fields = {"department": self.opd, "doctor": self.doctor, "diagnosis": "x", "opd_encounter_id": visit.pk, **scope}
        with self.assertRaisesRegex(services.IpdError, "OPD visit of this patient"):
            services.admit(patient=self.ram, bed_id=first.pk, **fields)
        admission = services.admit(patient=self.sita, bed_id=first.pk, **fields)
        self.assertEqual((admission.source, admission.opd_encounter_id), ("opd", visit.pk))
        self.assertEqual(list(selectors.admission_sources(self.facility, self.sita)["opd_visits"]), [])
        discharge.discharge(admission_id=admission.pk, kind="absconded", data={
            "note": "Bed empty", "last_seen_at": admission.admitted_at}, **scope)
        with self.assertRaisesRegex(services.IpdConflict, "already admitted from this OPD visit"):
            services.admit(patient=self.sita, bed_id=second.pk, **fields)


class TransferAndDoctorTests(IpdBase, TestCase):
    def test_transfer_keeps_the_history_and_leaves_a_bed_to_clean(self):
        admission = self.admit()
        path = f"admissions/{admission.pk}/transfer/"
        self.ipd(self.nurse, "post", path, {"bed_id": self.c.pk}, expect=400)
        self.ipd(self.nurse, "post", path, {"bed_id": self.a.pk, "reason": "x"}, expect=409)
        data = self.ipd(self.nurse, "post", path, {"bed_id": self.c.pk, "reason": "Needs intensive care"})
        self.assertEqual([(row["ward"], row["reason"]) for row in data["bed_history"]], [("MED", ""), ("ICU", "Needs intensive care")])
        self.assertEqual((data["bed"]["code"], self.state(self.a), self.state(self.c)), ("C", "vacated", "occupied"))

    def test_treating_doctor_hands_over_with_a_reason(self):
        admission = self.admit()
        path = f"admissions/{admission.pk}/doctor/"
        self.ipd(self.nurse, "post", path, {"reason": "x"}, expect=400)
        self.ipd(self.other_doctor, "post", path, {}, expect=400)
        data = self.ipd(self.other_doctor, "post", path, {"reason": "Shift change"})
        self.assertEqual([row["doctor_name"] for row in data["doctor_history"]], ["Synthetic doctor2", "Synthetic doctor"])
        self.assertTrue(data["is_my_patient"])
        emr_path = f"/api/v1/emr/encounters/{admission.encounter_id}/"
        self.assertEqual([self.client_for(user).get(emr_path).status_code for user in (self.doctor, self.other_doctor)], [404, 200])

    def test_round_notes_come_from_doctors_and_are_corrected_not_edited(self):
        admission = self.admit()
        path = f"admissions/{admission.pk}/rounds/"
        self.ipd(self.nurse, "post", path, {"text": "x"}, expect=400)
        first = self.ipd(self.other_doctor, "post", path, {"text": "Bteter", "plan": "Continue"}, expect=201)
        later = {"text": "x", "noted_at": timezone.now() + timedelta(hours=1)}
        self.ipd(self.doctor, "post", path, later, expect=400)
        self.ipd(self.doctor, "post", path, {**later, "noted_at": admission.admitted_at - timedelta(hours=1)}, expect=400)
        self.leave(admission)
        self.ipd(self.doctor, "post", path, {"text": "Too late"}, expect=409)
        self.ipd(self.doctor, "post", path, {"text": "Better", "corrects_id": first["id"]}, expect=201)
        self.ipd(self.doctor, "post", path, {"text": "Again", "corrects_id": first["id"]}, expect=409)
        self.assertEqual({(row["text"], row["corrected"]) for row in self.ipd(self.nurse, "get", path)},
                         {("Better", False), ("Bteter", True)})


class BedTimeTests(IpdBase, TestCase):
    def at(self, day, hour, minute=0):
        return timezone.make_aware(datetime(2026, 1, day, hour, minute))

    def stay(self, unit, move_rule, start, moves, end, cutoff=None):
        """{class code: quantity} for a stay that begins on a general bed."""
        rule = BedChargeRule(unit=unit, move_rule=move_rule, cutoff_hour=cutoff)
        with transaction.atomic():
            rule.facility = self.facility
            rule.save()
            admission = self.admit(now=start)
            admission.charge_rule = rule
            for when, bed in moves:
                services.transfer(facility=self.facility, admission_id=admission.pk, bed_id=bed.pk, reason="x", user=self.nurse, now=when)
            result = {bed_class.code: count for bed_class, count in selectors.bed_time(admission, end)}
            transaction.set_rollback(True)
        return result

    def test_each_unit(self):
        start = self.at(1, 10)
        for unit, cutoff, end, expected in (
                ("day_cutoff", 12, self.at(1, 11), 1), ("day_cutoff", 12, self.at(1, 13), 2), ("day_cutoff", 12, self.at(2, 12), 2),
                ("day_cutoff", 12, self.at(2, 12, 1), 3), ("day_cutoff", 0, self.at(2, 9), 2), ("day_24h", None, self.at(2, 10), 1),
                ("day_24h", None, self.at(2, 10, 1), 2), ("hour", None, self.at(1, 12, 30), 3), ("hour", None, start, 1)):
            with self.subTest(unit=unit, cutoff=cutoff, end=end):
                self.assertEqual(self.stay(unit, "last", start, [], end, cutoff), {"GENERAL": expected})

    def test_a_day_with_a_move_is_charged_once_for_the_class_the_hospital_chose(self):
        moves = [(self.at(2, 15), self.c)]
        self.assertEqual(self.stay("day_24h", "first", self.at(1, 10), moves, self.at(4, 9)), {"GENERAL": 2, "CABIN": 1})
        self.assertEqual(self.stay("day_24h", "last", self.at(1, 10), moves, self.at(4, 9)), {"GENERAL": 1, "CABIN": 2})
        # Two moves inside one day: the class in between is not charged.
        moves = [(self.at(1, 11), self.c), (self.at(1, 12), self.b)]
        self.assertEqual(self.stay("day_24h", "last", self.at(1, 10), moves, self.at(1, 20)), {"GENERAL": 1})

    def test_discharge_captures_one_unpriced_charge_per_class_under_the_rule_at_admission(self):
        start = timezone.now() - timedelta(days=3, minutes=5)
        services.save_charge_rule(facility=self.facility, user=self.admin, unit="day_24h", move_rule="last")
        admission = self.admit(now=start)
        services.transfer(facility=self.facility, admission_id=admission.pk, bed_id=self.c.pk, reason="x", user=self.nurse,
                          now=start + timedelta(days=2, hours=1))
        services.save_charge_rule(facility=self.facility, user=self.admin, unit="hour", move_rule="last")
        shown = self.ipd(self.nurse, "get", f"admissions/{admission.pk}/")
        self.assertEqual((shown["bed_time_unit"], [(row["bed_class"], row["quantity"]) for row in shown["bed_time"]]),
                         ("day_24h", [("General", 2), ("Cabin", 2)]))
        self.leave(admission)
        self.assertEqual({(row.service_code, row.quantity, row.unit_price) for row in PendingCharge.objects.all()},
                         {("IPD-BED-GENERAL", Decimal(2), None), ("IPD-BED-CABIN", Decimal(2), None)})


class DischargeTests(IpdBase, TestCase):
    def setUp(self):
        super().setUp()
        self.admission = self.admit(now=timezone.now() - timedelta(hours=5))
        self.path = f"admissions/{self.admission.pk}/"

    def close(self, body, user=None, expect=200):
        return self.ipd(user or self.doctor, "post", self.path + "discharge/", body, expect=expect)

    def test_checklist_and_signed_summary_hold_back_an_ordinary_discharge(self):
        required, optional = (self.ipd(self.admin, "post", "checklist-items/", {"label": label, "is_required": label == "Papers"},
                                       expect=201)["id"] for label in ("Papers", "Survey"))
        self.assertIn("Papers", self.close({"kind": "discharge"}, expect=409)["detail"])
        tick = self.path + "checklist/"
        self.ipd(self.nurse, "post", tick, {"item_id": uuid4(), "done": True}, expect=400)
        self.ipd(self.nurse, "post", tick, {"item_id": required, "done": True})
        self.ipd(self.nurse, "post", tick, {"item_id": required, "done": False, "note": "Copy missing"})
        self.close({"kind": "discharge"}, expect=409)
        rows = self.ipd(self.nurse, "post", tick, {"item_id": required, "done": True})
        self.assertEqual({row["item_id"]: row["done"] for row in rows}, {required: True, optional: False})
        self.assertIn("summary", self.close({"kind": "discharge"}, expect=409)["detail"])
        self.sign(self.admission)
        self.order(self.admission)
        data = self.close({"kind": "discharge"})
        self.assertEqual((data["status"], data["discharge"]["kind"], self.state(self.a)), ("discharged", "discharge", "vacated"))
        self.assertEqual(MedicationOrder.objects.get().status, "stopped")
        self.assertEqual(Encounter.objects.get(pk=self.admission.encounter_id).status, "completed")
        self.close(LAMA, expect=409)
        with self.assertRaises(AppendOnlyError):
            Discharge.objects.get().delete()
        self.admit(self.admission.patient, self.b)  # the patient may come back

    def test_each_outcome_needs_its_own_fields(self):
        now = timezone.now()
        for body in ({"kind": "vanish"}, {"kind": "refer", "note": "No ICU"}, {"kind": "refer", "referred_to": "Elsewhere"},
                     {**LAMA, "risks_explained": False}, {**LAMA, "signed_by_name": ""}, {**LAMA, "note": " "},
                     {"kind": "death", "note": "x"}, {"kind": "death", "note": "x", "died_at": now + timedelta(hours=1)},
                     {"kind": "death", "note": "x", "died_at": now - timedelta(days=1)}, {"kind": "death", "died_at": now},
                     {"kind": "absconded", "note": "x"}, {"kind": "absconded", "last_seen_at": now},
                     {**LAMA, "referred_to": "Elsewhere"}):
            with self.subTest(body):
                self.close(body, expect=400)
        self.assertEqual((Discharge.objects.count(), self.state(self.a)), (0, "occupied"))

    def test_only_the_treating_doctor_decides_but_a_nurse_records_leaving(self):
        self.sign(self.admission)
        death = {"kind": "death", "note": "x", "died_at": timezone.now()}
        for user in (self.nurse, self.other_doctor):
            for body in ({"kind": "discharge"}, {"kind": "refer", "note": "x", "referred_to": "y"}, death):
                self.assertIn("treating doctor", self.close(body, user=user, expect=400)["detail"])
        self.close({"kind": "absconded", "note": "Bed empty", "last_seen_at": timezone.now()}, user=self.nurse)

    def test_referral_needs_the_summary_and_leaving_against_advice_does_not(self):
        body = {"kind": "refer", "note": "No ICU bed", "referred_to": "Synthetic Hospital"}
        self.close(body, expect=409)
        self.sign(self.admission)
        self.assertEqual(self.close(body)["discharge"]["referred_to"], "Synthetic Hospital")
        second = self.admit(self.patient("Second Example"), self.b)
        self.ipd(self.nurse, "post", f"admissions/{second.pk}/discharge/", LAMA)
        self.sign(second)

    def test_death_follows_emergency(self):
        self.close({"kind": "death", "note": "Cardiac arrest", "died_at": timezone.now()})
        patient = Patient.objects.get(pk=self.admission.patient_id)
        self.assertEqual(patient.status, "deceased")
        with self.assertRaisesRegex(emergency.EmergencyError, "deceased"):
            self.visit(patient)

    def test_unknown_patient_who_died_stays_unknown_but_cannot_return(self):
        Patient.objects.filter(pk=self.admission.patient_id).update(status="unknown")
        self.close({"kind": "death", "note": "Trauma", "died_at": timezone.now()})
        patient = Patient.objects.get(pk=self.admission.patient_id)
        self.assertEqual(patient.status, "unknown")
        with self.assertRaises(emergency.EmergencyError):
            self.visit(patient)
        with self.assertRaisesRegex(services.IpdError, "deceased"):
            self.admit(patient, self.b)

    def test_summary_is_assembled_from_the_record_then_edited_signed_and_locked(self):
        services.add_note(facility=self.facility, admission_id=self.admission.pk, kind="round", text="Afebrile", plan="Home", user=self.doctor)
        emr.add_diagnosis(self.admission.encounter_id, practitioner_id=self.doctor_profile.pk, text="Typhoid")
        nursing.record_vitals(facility=self.facility, admission_id=self.admission.pk, values={"pulse": 82}, user=self.nurse)
        self.dose(self.order(self.admission))
        path = self.path + "summary/"
        data = self.ipd(self.doctor, "get", path)
        sections = data["sections"]
        self.assertEqual((data["version"], sections["diagnosis"], sections["presentation"], sections["advice"]),
                         (0, "Typhoid", "Fever for a week", ""))
        self.assertIn("Afebrile Plan: Home", sections["course"])
        self.assertIn("Synthetic medicine 1 tablet, by mouth, 1 dose given", sections["treatment"])
        self.assertIn("pulse 82/min", sections["condition"])
        for user in (self.nurse, self.other_doctor):
            hidden = self.ipd(user, "get", path)
            self.assertEqual((hidden["sections"], hidden["assembled"], hidden["can_write"]), (None, None, False))
        self.ipd(self.other_doctor, "put", path, {**SUMMARY, "version": 0}, expect=400)
        self.ipd(self.doctor, "put", path, {"version": 0, "diagnosis": "Typhoid"})
        self.ipd(self.doctor, "put", path, {**SUMMARY, "version": 0}, expect=409)
        self.ipd(self.doctor, "post", path + "sign/", {"version": 1}, expect=400)
        self.ipd(self.doctor, "post", path + "addenda/", {"text": "x"}, expect=409)
        self.ipd(self.doctor, "put", path, {**SUMMARY, "version": 1})
        self.ipd(self.doctor, "post", path + "sign/", {"version": 1}, expect=409)
        self.assertTrue(self.ipd(self.doctor, "post", path + "sign/", {"version": 2})["signed_at"])
        self.ipd(self.doctor, "put", path, {**SUMMARY, "version": 2}, expect=409)
        self.ipd(self.doctor, "post", path + "addenda/", {"text": "Culture negative"})
        seen = self.ipd(self.nurse, "get", path)
        self.assertEqual((seen["sections"]["course"], seen["addenda"][0]["text"]), (SUMMARY["course"], "Culture negative"))
        self.assertEqual(SummaryVersion.objects.count(), 2)

    def test_gate_pass_waits_for_a_recorded_clearance(self):
        gate, clear = self.path + "gate-pass/", self.path + "clearance/"
        self.ipd(self.admin, "post", clear, {"reason": "Paid"}, expect=409)  # still on the ward
        self.close(LAMA)
        self.assertIn("not cleared", self.ipd(self.desk, "post", gate, {"released_to": "self"}, expect=409)["detail"])
        row = self.ipd(self.cashier, "get", "leaving/")[0]
        self.assertEqual((row["outcome"], row["clearance"], [(c["description"], c["unit_price"]) for c in row["charges"]]),
                         ("lama", None, [("Bed, General (days)", None)]))
        self.ipd(self.admin, "post", clear, {}, expect=400)
        self.assertEqual(self.ipd(self.admin, "post", clear, {"reason": "Receipt 12"}, expect=201)["recorded_by_name"],
                         "Synthetic admin")
        self.ipd(self.admin, "post", clear, {"reason": "Again"}, expect=409)
        self.ipd(self.desk, "post", gate, {}, expect=400)
        data = self.ipd(self.desk, "post", gate, {"released_to": "Brother"}, expect=201)
        self.assertEqual(data["number"], f"GP-{bs_year(timezone.now())}-0000001")
        self.ipd(self.desk, "post", gate, {"released_to": "Brother"}, expect=409)
        self.assertEqual(self.ipd(self.desk, "get", "leaving/"), [])
        with self.assertRaises(AppendOnlyError):
            GatePass.objects.get().save()

    def test_an_absconded_patient_gets_no_gate_pass(self):
        self.close({"kind": "absconded", "note": "x", "last_seen_at": timezone.now()})
        self.assertEqual(self.ipd(self.desk, "get", "leaving/"), [])
        self.ipd(self.admin, "post", self.path + "clearance/", {"reason": "x"}, expect=409)

    def test_audit_rows_carry_no_patient_data(self):
        self.ipd(self.doctor, "post", self.path + "rounds/", {"text": "SECRET-NOTE"}, expect=201)
        self.close({**LAMA, "note": "SECRET-REASON"})
        text = " ".join(str(row.metadata) for row in SecurityAuditEvent.objects.filter(action__startswith="ipd."))
        for secret in ("SECRET", "Relative", "Fever", self.admission.patient.name, str(self.admission.patient_id)):
            self.assertNotIn(secret, text)


class IsolationTests(IpdBase, TestCase):
    def fill(self):
        """One row in every inpatient table."""
        scope = {"facility": self.facility}
        item = self.place("checklist_item", label="Papers")
        services.reserve_bed(bed_id=self.b.pk, patient=self.patient("Held Example"), user=self.desk, **scope)
        admission = self.admit(particulars={"attendant_name": "x"})
        one = {"admission_id": admission.pk, **scope}
        services.add_note(kind="nursing", text="x", user=self.nurse, **one)
        nursing.record_fluid(direction="in", kind="oral", volume_ml=100, user=self.nurse, **one)
        handover = nursing.write_handover(ward_id=self.med.pk, shift="Day", summary="x", user=self.nurse,
                                          items=[{"admission_id": admission.pk, "note": "x"}], **scope)
        nursing.acknowledge_handover(handover_id=handover.pk, user=self.nurse2, **scope)
        self.dose(self.order(admission))
        discharge.tick_checklist(item_id=item.pk, done=True, user=self.nurse, **one)
        self.sign(admission)
        discharge.add_summary_addendum(text="x", user=self.doctor, **one)
        self.leave(admission, "discharge", note="")
        discharge.approve_settlement(reason="Paid", user=self.cashier, **one)
        discharge.issue_gate_pass(released_to="self", user=self.desk, **one)
        return admission, handover

    def assert_isolated(self, facility):
        admission, handover = self.fill()
        order = MedicationOrder.objects.get()
        users = {role: self.staff(role[:4], role, facility)
                 for role in ("Doctor", "Nurse", "Hospital administrator", "Cashier / billing")}
        doctor, nurse, admin = users["Doctor"], users["Nurse"], users["Hospital administrator"]
        for path in ("board/", "admissions/", "admission-requests/", "leaving/"):
            self.assertEqual(self.ipd(doctor, "get", path, facility=facility), [])
        setup = self.ipd(admin, "get", "setup/", facility=facility)
        self.assertEqual((setup["charge_rule"], setup["wards"], setup["bed_classes"], setup["checklist"]), (None, [], [], []))
        self.assertEqual(self.ward_api(nurse, "get", "worklist/", facility=facility), {"wards": [], "patients": []})
        self.assertEqual(self.ward_api(nurse, "get", "handovers/", facility=facility), [])
        one = f"admissions/{admission.pk}/"
        dose = {"outcome": "given", "seen_records": 1}
        medicine = {"drug_name": "x", "dose": "1", "route": "oral", "schedule": "once"}
        calls = [
            *[(self.ipd, doctor, "get", one + path, None) for path in ("", "particulars/", "rounds/", "checklist/", "summary/")],
            *[(self.ward_api, nurse, "get", one + path, None) for path in ("notes/", "vitals/", "fluids/", "mar/")],
            (self.ipd, doctor, "post", one + "particulars/", {}), (self.ipd, doctor, "post", one + "cancel/", {"reason": "x"}),
            (self.ipd, doctor, "post", one + "transfer/", {"bed_id": self.c.pk, "reason": "x"}),
            (self.ipd, doctor, "post", one + "doctor/", {"reason": "x"}), (self.ipd, doctor, "post", one + "rounds/", {"text": "x"}),
            (self.ipd, doctor, "post", one + "checklist/", {"item_id": uuid4(), "done": True}),
            (self.ipd, doctor, "put", one + "summary/", {"version": 1}), (self.ipd, doctor, "post", one + "summary/sign/", {"version": 1}),
            (self.ipd, doctor, "post", one + "summary/addenda/", {"text": "x"}), (self.ipd, doctor, "post", one + "discharge/", LAMA),
            (self.ipd, admin, "post", one + "clearance/", {"reason": "x"}),
            (self.ipd, nurse, "post", one + "gate-pass/", {"released_to": "x"}),
            (self.ipd, nurse, "get", f"beds/{self.a.pk}/history/", None),
            (self.ipd, nurse, "post", f"beds/{self.a.pk}/state/", {"action": "cleaned"}),
            (self.ipd, nurse, "post", f"beds/{self.a.pk}/reservation/", {"patient_id": admission.patient_id}),
            (self.ipd, nurse, "delete", f"beds/{self.b.pk}/reservation/", None),
            (self.ipd, doctor, "get", f"patients/{admission.patient_id}/admit-options/", None),
            *[(self.ipd, admin, "patch", f"{kind}/{row.pk}/", {"name": "x"}) for kind, row in (
                ("wards", self.med), ("rooms", self.room), ("bed-classes", self.general), ("beds", self.a))],
            (self.ward_api, nurse, "post", one + "notes/", {"text": "x"}), (self.ward_api, nurse, "post", one + "vitals/", {"pulse": 80}),
            (self.ward_api, nurse, "post", one + "fluids/", {"direction": "in", "kind": "oral", "volume_ml": 5}),
            (self.ward_api, doctor, "post", one + "orders/", medicine),
            (self.ward_api, doctor, "post", f"orders/{order.pk}/stop/", {"reason": "x"}),
            (self.ward_api, nurse, "post", f"orders/{order.pk}/doses/", dose),
            (self.ward_api, nurse, "post", f"handovers/{handover.pk}/acknowledge/", {}),
        ]
        for call, user, method, path, body in calls:
            with self.subTest(f"{method} {path}"):
                call(user, method, path, body, expect=404, facility=facility)
        # Setup rows and beds of another facility are refused as parts of one's own.
        self.ipd(admin, "post", "rooms/", {"ward_id": self.med.pk, "code": "X"}, expect=400, facility=facility)
        self.ward_api(nurse, "post", "handovers/", {"ward_id": self.med.pk, "shift": "x", "summary": "x"}, expect=400, facility=facility)
        self.assertEqual(self.client_for(self.nurse, facility).get("/api/v1/ipd/board/").status_code, 403)

    def test_other_facility_of_the_same_group(self):
        facility = Facility.objects.create(code="E05", name="Branch", group_code="E05", tenant=self.tenant)
        ensure_facility_modules(facility)
        for module in ("ipd", "nursing"):
            set_module_enabled(facility, module, True)
        self.assert_isolated(facility)

    def test_other_tenant(self):
        _, facility = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        for module in ("ipd", "nursing"):
            set_module_enabled(facility, module, True)
        self.assert_isolated(facility)

    def test_manager_and_database_policy_hide_every_table_from_other_tenants(self):
        self.fill()
        other, _ = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        from django.apps import apps
        models = list(apps.get_app_config("ipd").get_models())
        self.assertEqual(len(models), 26)
        with tenant_context(other):
            self.assertEqual([model.__name__ for model in models if model.objects.exists()], [])
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'hms_rls_verify') "
                "THEN CREATE ROLE hms_rls_verify NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;")
            cursor.execute("GRANT USAGE ON SCHEMA public TO hms_rls_verify")
            for model in models:
                cursor.execute(f"GRANT SELECT ON {model._meta.db_table} TO hms_rls_verify")
            cursor.execute("SET LOCAL ROLE hms_rls_verify")
            for tenant, visible in ((self.tenant, True), (other, False)):
                cursor.execute("SELECT set_config('app.current_tenant_id', %s, true)", [str(tenant.pk)])
                for model in models:
                    cursor.execute(f"SELECT count(*) FROM {model._meta.db_table}")
                    self.assertEqual(cursor.fetchone()[0] > 0, visible, model.__name__)
            cursor.execute("RESET ROLE")
            cursor.execute("SELECT set_config('app.current_tenant_id', '', true)")
