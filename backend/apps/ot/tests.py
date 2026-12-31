"""Booking, checklists, theatre records, implants, notes, access and isolation."""
from datetime import timedelta
from uuid import uuid4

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
from apps.ipd import services as ipd
from apps.ot import services
from apps.ot.models import Operation, TheatreEntry
from apps.ot.services import OtConflict, OtError
from apps.ot.tests_base import NOTE, OtBase
from apps.patients import merge_services
from apps.patients.models import Patient
from apps.stores.models import InventoryItem, StockBatch, StockLedger


class AccessTests(OtBase, TestCase):
    def endpoints(self):
        """method, path, a role that may call it, a role that may not."""
        one, x = f"operations/{self.book().pk}/", uuid4()
        setup = [row for kind in ("theatres", "procedures", "checklist-lines") for row in (
            ("post", f"{kind}/", self.admin, self.nurse), ("patch", f"{kind}/{x}/", self.admin, self.doctor))]
        return [
            ("get", "setup/", self.admin, self.desk), ("put", "setup/", self.admin, self.doctor), *setup,
            ("get", "operations/", self.nurse, self.desk), ("post", "operations/", self.nurse, self.admin),
            ("get", one, self.nurse, self.admin), ("post", one + "booking/", self.nurse, self.admin),
            ("post", one + "cancel/", self.doctor, self.admin), ("post", one + "team/", self.doctor, self.nurse),
            ("post", one + "consents/", self.nurse, self.admin), ("post", one + "checklists/", self.nurse, self.admin),
            ("post", one + "leave-theatre/", self.nurse, self.admin), ("post", one + "anaesthesia/", self.doctor, self.nurse),
            ("post", one + "recovery/", self.nurse, self.admin), ("post", one + "implants/", self.nurse, self.admin),
            ("post", one + "return/", self.nurse, self.admin), ("get", one + "note/", self.nurse, self.admin),
            ("put", one + "note/", self.doctor, self.nurse), ("post", one + "note/sign/", self.doctor, self.nurse),
            ("post", one + "note/addenda/", self.doctor, self.nurse),
            ("get", "implant-batches/?q=SYN", self.nurse, self.admin), ("get", "recall/?q=SYN", self.admin, self.cashier),
        ]

    def status(self, user, method, path):
        body = None if method == "get" else {}
        return getattr(self.client_for(user), method)(f"/api/v1/ot/{path}", body, format="json").status_code

    def test_every_endpoint_is_listed_and_needs_its_permission(self):
        from apps.ot.urls import urlpatterns
        rows = self.endpoints()
        views = [(route, method) for route in urlpatterns for method in ("get", "post", "put", "patch", "delete")
                 if hasattr(route.callback.view_class, method) and method in route.callback.view_class.http_method_names]
        self.assertEqual(len(rows), len(views))
        for method, path, allowed, denied in rows:
            with self.subTest(f"{method} {path}"):
                self.assertEqual(self.status(denied, method, path), 403)
                self.assertNotIn(self.status(allowed, method, path), (401, 403, 405, 500))

    def test_every_endpoint_is_closed_when_the_module_is_off(self):
        rows = self.endpoints()
        services.cancel(**self.one(Operation.objects.get()), reason="x")
        set_module_enabled(self.facility, "ot", False)
        for method, path, allowed, _ in rows:
            with self.subTest(f"{method} {path}"):
                self.assertEqual(self.status(allowed, method, path), 403)
        with self.assertRaisesRegex(OtError, "switched off"):
            self.book()

    def test_module_is_off_by_default_and_stays_on_while_operations_are_open(self):
        _, facility = onboard_tenant(slug="o-2", name="P2", plan_code="growth", facility_code="O09", facility_name="P2")
        self.assertFalse(is_module_enabled(facility, "ot"))
        operation = self.recovering()
        with self.assertRaisesRegex(ModuleLockedError, "1 operations"):
            set_module_enabled(self.facility, "ot", False)
        self.finish(operation)
        self.change(self.book(start=5, end=6))  # postponed operations are open too
        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "ot", False)

    def test_open_operations_and_unsigned_notes_block_a_patient_merge(self):
        patient, on_file = self.patient("Duplicate Example"), self.patient()

        def blockers():
            with transaction.atomic():
                state, summary = merge_services.inspect_pair(patient, on_file, self.facility)
                merge_services.digest(state)
                return summary["blockers"]

        unbilled = "Charges are waiting to be billed. Bill or cancel them first."
        operation = self.book(patient)
        self.assertEqual(blockers(), ["An operation is booked or not finished."])
        self.finish(self.recovering(operation))
        self.assertEqual(blockers(), ["A past operation still needs its signed note.", unbilled])
        self.sign_note(operation)
        self.assertEqual(blockers(), [unbilled])
        for charge in PendingCharge.objects.all():
            cancel_charge(facility=self.facility, charge_id=charge.pk, reason="Not billed", actor=self.admin)
        self.assertEqual(blockers(), [])

    def test_audit_rows_carry_no_patient_data(self):
        operation = self.recovering(self.book(details="SECRET-DETAIL"))
        self.implant(operation, body_site="SECRET-SITE")
        services.add_entry(**self.one(operation), record="recovery", kind="event", text="SECRET-EVENT")
        self.finish(operation, condition="SECRET-CONDITION")
        self.ot(self.nurse, "get", f"operations/{operation.pk}/")
        self.ot(self.admin, "get", "recall/?q=SYN-B1")
        rows = SecurityAuditEvent.objects.filter(action__startswith="ot.")
        self.assertGreater(rows.count(), 8)
        text = " ".join(str(row.metadata) for row in rows)
        for secret in ("SECRET", "SYN-B1", "Synthetic signer", operation.patient.name, str(operation.patient_id)):
            self.assertNotIn(secret, text)


class SetupTests(OtBase, TestCase):
    def test_nothing_is_preset_and_booking_waits_for_the_hospitals_choices(self):
        _, facility = onboard_tenant(slug="o-n", name="N", plan_code="growth", facility_code="O07", facility_name="N")
        set_module_enabled(facility, "ot", True)
        data = self.ot(self.staff("adm", "Hospital administrator", facility), "get", "setup/", facility=facility)
        self.assertEqual((data["charge_rule"], data["theatres"], data["procedures"], data["checklist"]), (None, [], [], []))
        self.assertEqual(len(data["missing"]), 7)
        with self.assertRaisesRegex(OtError, "setup is not complete: how theatre time is counted"):
            self.book(self.patient(facility=facility), facility=facility)
        self.assertEqual(self.ot(self.admin, "get", "setup/")["missing"], [])

    def test_codes_are_unique_and_a_stage_keeps_a_line(self):
        self.ot(self.admin, "post", "theatres/", {"code": "T1", "name": "Again"}, expect=409)
        line = self.lines["time_out"]
        self.assertIn("last line", self.ot(
            self.admin, "patch", f"checklist-lines/{line.pk}/", {"is_active": False}, expect=409)["detail"])
        self.ot(self.admin, "post", "checklist-lines/", {"stage": "time_out", "label": "Second line"}, expect=201)
        self.ot(self.admin, "patch", f"checklist-lines/{line.pk}/", {"is_active": False})
        self.book()
        self.ot(self.admin, "patch", f"theatres/{self.t1.pk}/", {"is_active": False}, expect=409)
        self.ot(self.admin, "patch", f"theatres/{self.t2.pk}/", {"is_active": False})
        with self.assertRaisesRegex(OtError, "theatre in use"):
            self.book(self.patient("Second Example"), theatre_id=self.t2.pk, start=5, end=6)


class BookingTests(OtBase, TestCase):
    def test_booking_through_the_api(self):
        admission = self.admit()
        row = self.ot(self.nurse, "post", "operations/", {
            "patient_id": admission.patient_id, "department_id": self.ward.pk, "procedure_id": self.procedure.pk, "side": "right",
            "urgency": "elective", "anaesthesia": "regional", "theatre_id": self.t1.pk, "surgeon_id": self.doctor_profile.pk,
            "anaesthetist_id": self.other_profile.pk, "starts_at": self.at(1), "ends_at": self.at(2)}, expect=201)
        self.assertRegex(row["number"], r"^OT-\d{4}-0000001$")
        self.assertEqual((row["status"], row["bed"]["code"]), ("booked", "A"))
        day = timezone.localdate(self.at(1))
        self.assertEqual([each["id"] for each in self.ot(self.nurse, "get", f"operations/?date={day}")], [row["id"]])
        self.assertEqual(self.ot(self.nurse, "get", f"operations/?date={day - timedelta(days=3)}"), [])
        self.assertEqual(len(self.ot(self.nurse, "get", f"operations/?search={row['number']}")), 1)

    def test_theatre_surgeon_anaesthetist_and_patient_are_never_booked_twice(self):
        patient, other = self.patient(), self.patient("Second Example")
        self.book(patient)
        free = {"theatre_id": self.t2.pk, "surgeon": self.third_profile, "anaesthesia": "local", "anaesthetist": None}
        cases = [
            (other, {**free, "theatre_id": self.t1.pk}, "the theatre already"),
            (other, {**free, "surgeon": self.doctor_profile}, "the surgeon already"),
            (other, {**free, "anaesthesia": "general", "anaesthetist": self.other_profile}, "the anaesthetist already"),
            # The same doctor in the other role is just as busy.
            (other, {**free, "surgeon": self.other_profile}, "the surgeon already"),
            (other, {**free, "anaesthesia": "general", "anaesthetist": self.doctor_profile}, "the anaesthetist already"),
            (patient, free, "the patient already"),
        ]
        for person, changes, message in cases:
            with self.subTest(message), self.assertRaisesRegex(OtConflict, message):
                self.book(person, start=1, end=3, **changes)
        with self.assertRaisesRegex(OtConflict, "OT-"):  # an emergency is not an exception
            self.book(other, start=1, end=3, urgency="emergency")
        self.assertEqual(self.book(other, start=2, end=3).status, "booked")  # one after the other is fine
        self.assertEqual(self.book(other, start=0, end=1, **free).status, "booked")
        self.assertEqual(sorted(int(row.number[-7:]) for row in Operation.objects.all()), [1, 2, 3])

    def test_bookings_that_make_no_sense_are_refused(self):
        for changes, message in (
                ({"start": -1}, "in the past"), ({"start": 3, "end": 2}, "end after it starts"), ({"end": 30}, "within 24 hours"),
                ({"anaesthetist": self.doctor_profile}, "two different doctors"), ({"anaesthetist": None}, "Choose the anaesthetist"),
                ({"surgeon": None}, "Choose a surgeon"), ({"procedure_id": uuid4()}, "procedure from"),
                ({"theatre_id": uuid4()}, "theatre in use")):
            with self.subTest(message), self.assertRaisesRegex(OtError, message):
                self.book(**changes)
        with self.assertRaisesRegex(OtError, "deceased"):
            patient = self.patient("Late Example")
            Patient.objects.filter(pk=patient.pk).update(status="deceased")
            self.book(patient)
        self.assertFalse(Operation.objects.exists())

    def test_moving_postponing_and_cancelling_need_a_reason_and_keep_the_history(self):
        operation = self.book()
        path = f"operations/{operation.pk}/"
        self.ot(self.nurse, "post", path + "booking/", {"reason": " "}, expect=400)
        data = self.ot(self.nurse, "post", path + "booking/", {"reason": "No blood"})
        self.assertEqual((data["status"], data["starts_at"], len(data["booking_history"])), ("postponed", None, 2))
        self.assertEqual(len(self.ot(self.nurse, "get", "operations/")), 1)  # it stays in sight
        self.book(self.patient("Second Example"))  # the slot is free again
        self.ot(self.nurse, "post", path + "booking/", {"reason": "x", "starts_at": self.at(1), "ends_at": self.at(2)}, expect=409)
        data = self.ot(self.nurse, "post", path + "booking/", {
            "reason": "Ready", "starts_at": self.at(3), "ends_at": self.at(4), "surgeon_id": self.third_profile.pk})
        self.assertEqual((data["status"], data["surgeon_id"], data["booking_history"][0]["reason"]),
                         ("booked", self.third_profile.pk, "Ready"))
        self.ot(self.nurse, "post", path + "cancel/", {"reason": ""}, expect=400)
        self.assertEqual(self.ot(self.nurse, "post", path + "cancel/", {"reason": "Patient went home"})["status"], "cancelled")
        self.ot(self.nurse, "post", path + "booking/", {"reason": "x"}, expect=409)
        self.assertFalse(PendingCharge.objects.exists())

    def test_the_database_refuses_two_patients_in_one_theatre(self):
        first = self.bring_to(self.book(), "sign_in")
        second = self.book(self.patient("Second Example"), start=3, end=4)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Operation.objects.filter(pk=second.pk).update(status="signed_in", entered_at=first.entered_at)


class ChecklistTests(OtBase, TestCase):
    def test_stages_follow_each_other_and_none_can_be_skipped(self):
        operation = self.book()
        self.consent(operation)
        for stage in ("sign_in", "time_out", "sign_out"):
            with self.subTest(stage), self.assertRaises(OtConflict):
                self.confirm(operation, stage)
        with self.assertRaises(OtConflict):
            services.leave_theatre(**self.one(operation))
        self.confirm(operation, "pre_op")
        for stage, wrong, status in (("sign_in", "sign_out", "signed_in"), ("time_out", "sign_in", "operating"),
                                     ("sign_out", "time_out", "signed_out")):
            with self.assertRaises(OtConflict):
                self.confirm(operation, wrong)
            self.assertEqual(self.confirm(operation, stage, self.doctor if stage == "time_out" else None).status, status)
            with self.assertRaises(OtConflict):
                self.confirm(operation, stage)
        data = self.ot(self.nurse, "get", f"operations/{operation.pk}/")
        self.assertEqual([(row["stage"], row["recorded_by_name"]) for row in data["checklists"]],
                         [("pre_op", "Synthetic nurse"), ("sign_in", "Synthetic nurse"), ("time_out", "Synthetic doctor"),
                          ("sign_out", "Synthetic nurse")])

    def test_every_line_is_answered_and_a_required_no_stops(self):
        reminder = self.setup("checklist_line", stage="pre_op", label="Reminder", is_required=False)
        operation = self.book()
        path = f"operations/{operation.pk}/checklists/"
        required = {"line_id": self.lines["pre_op"].pk, "answer": "yes"}

        def confirm(*answers, expect=201):
            return self.ot(self.nurse, "post", path, {"stage": "pre_op", "answers": answers}, expect=expect)

        confirm(required, expect=409)
        confirm(required, required, expect=409)
        confirm(required, {"line_id": reminder.pk, "answer": "no"}, expect=400)
        note = {"line_id": reminder.pk, "answer": "no", "note": "Not brought"}
        self.assertIn("must be done", confirm({**required, "answer": "no", "note": "x"}, note, expect=409)["detail"])
        self.assertTrue(confirm({**required, "answer": "na", "note": "Child"}, note)["pre_op_done"])
        services.save_setup(facility=self.facility, user=self.admin, kind="checklist_line", pk=reminder.pk, label="New words")
        answers = self.ot(self.nurse, "get", f"operations/{operation.pk}/")["checklists"][0]["answers"]
        self.assertEqual(sorted(row["label"] for row in answers), ["Reminder", "Synthetic pre_op line"])

    def test_the_pre_op_checklist_is_done_again_after_the_booking_changes(self):
        operation = self.book()
        self.consent(operation)
        self.confirm(operation, "pre_op")
        self.change(operation, starts_at=self.at(1), ends_at=self.at(2))
        with self.assertRaisesRegex(OtConflict, "pre-op checklist"):
            self.confirm(operation, "sign_in")
        self.confirm(operation, "pre_op")
        self.confirm(operation, "sign_in")

    def test_an_emergency_may_leave_the_ward_unprepared_but_never_skips_a_safety_stage(self):
        operation = self.book(urgency="emergency")
        self.assertRaises(OtError, self.confirm, operation, "pre_op", answers=self.answers("pre_op", "no", "Bleeding"))
        self.confirm(operation, "pre_op", self.doctor, answers=self.answers("pre_op", "no", "Bleeding"))
        with self.assertRaisesRegex(OtError, "registration"):
            services.record_consent(**self.one(operation), kind="emergency", note="Unconscious")
        services.record_consent(**self.one(operation, self.doctor), kind="emergency", note="Unconscious")
        with self.assertRaisesRegex(OtConflict, "must be done"):
            self.confirm(operation, "sign_in", self.doctor, answers=self.answers("sign_in", "no", "Bleeding"))
        self.assertEqual(self.confirm(operation, "sign_in").status, "signed_in")
        planned = self.book(self.patient("Second Example"), theatre_id=self.t2.pk, start=3, end=4)
        with self.assertRaisesRegex(OtError, "Only an emergency"):
            services.record_consent(**self.one(planned, self.doctor), kind="emergency", note="x")

    def test_consent_is_needed_covers_anaesthesia_and_can_be_withdrawn(self):
        operation = self.book()
        self.confirm(operation, "pre_op")
        with self.assertRaisesRegex(OtConflict, "consent first"):
            self.confirm(operation, "sign_in")
        self.consent(operation, covers_anaesthesia=False)
        with self.assertRaisesRegex(OtConflict, "cover anaesthesia"):
            self.confirm(operation, "sign_in")
        with self.assertRaisesRegex(OtError, "who gave consent"):
            self.consent(operation, given_by=" ")
        self.consent(operation)
        self.confirm(operation, "sign_in")
        self.consent(operation, kind="refused", note="Changed their mind")
        with self.assertRaisesRegex(OtConflict, "withdrawn"):
            self.confirm(operation, "time_out")
        services.cancel(**self.one(operation), reason="Consent withdrawn")
        self.assertFalse(PendingCharge.objects.exists())

    def test_a_patient_who_died_after_booking_is_not_signed_in(self):
        operation = self.bring_to(self.book(), "pre_op")
        Patient.objects.filter(pk=operation.patient_id).update(status="deceased")
        with self.assertRaisesRegex(OtConflict, "deceased"):
            self.confirm(operation, "sign_in")
        services.cancel(facility=self.facility, operation_id=operation.pk, reason="The patient died", user=self.nurse)

    def test_sign_in_needs_a_free_theatre_and_the_booked_time(self):
        first, second = self.book(), self.book(self.patient("Second Example"), start=2, end=3)
        self.bring_to(first, "time_out")
        self.consent(second)
        self.confirm(second, "pre_op")
        with self.assertRaisesRegex(OtConflict, "another patient"):
            self.confirm(second, "sign_in")
        far = self.book(self.patient("Third Example"), start=48, end=49)
        with self.assertRaisesRegex(OtConflict, "another time"):
            self.bring_to(far, "sign_in")
        with self.assertRaises(OtConflict):
            services.cancel(**self.one(first), reason="x")  # after time-out it is finished, not cancelled


class RecordTests(OtBase, TestCase):
    def test_leaving_the_theatre_charges_procedure_and_started_blocks_of_time(self):
        operation = self.book()
        self.bring_to(operation, "sign_out")
        Operation.objects.filter(pk=operation.pk).update(entered_at=self.now - timedelta(minutes=61))
        operation = services.leave_theatre(**self.one(operation), now=self.now + timedelta(seconds=1))
        self.assertEqual(operation.status, "recovery")
        self.assertEqual(
            [(row.service_code, row.quantity, row.unit_price) for row in PendingCharge.objects.order_by("service_code")],
            [("OT-PROC-SYN1", 1, None), ("OT-TIME-T1", 3, None)])
        self.assertEqual(self.book(self.patient("Second Example")).status, "booked")  # the theatre is free at once

    def test_theatre_time_uses_the_rule_at_booking(self):
        operation = self.book()
        services.save_charge_rule(facility=self.facility, user=self.admin, block_minutes=1)
        self.recovering(operation)
        self.assertEqual(PendingCharge.objects.get(charge_key="time").quantity, 1)

    def test_anaesthesia_record_is_timed_append_only_and_kept_by_doctors(self):
        operation = self.book()
        path = f"operations/{operation.pk}/"
        self.ot(self.other_doctor, "post", path + "anaesthesia/", {"kind": "assessment", "text": "Fit"}, expect=201)
        self.ot(self.other_doctor, "post", path + "anaesthesia/", {"kind": "readings", "pulse": 80}, expect=409)
        self.bring_to(operation, "sign_in")
        for body in ({"kind": "readings"}, {"kind": "readings", "bp_systolic": 90}, {"kind": "drug", "text": "Medicine"},
                     {"kind": "event", "text": ""}, {"kind": "event", "text": "x", "pulse": 80}, {"kind": "readings", "spo2": 101},
                     {"kind": "event", "text": "x", "at": self.at(2)}, {"kind": "event", "text": "x", "at": self.at(-2)}):
            with self.subTest(body):
                self.ot(self.other_doctor, "post", path + "anaesthesia/", body, expect=400)
        self.ot(self.other_doctor, "post", path + "anaesthesia/", {"kind": "readings", "pulse": 0, "spo2": 80}, expect=201)
        data = self.ot(self.other_doctor, "post", path + "anaesthesia/", {
            "kind": "drug", "text": "Synthetic medicine", "dose": "1 ml IV"}, expect=201)
        wrong = data["entries"][-1]
        fix = {"kind": "drug", "text": "Dose was 2 ml", "dose": "2 ml IV", "corrects_id": wrong["id"]}
        data = self.ot(self.other_doctor, "post", path + "anaesthesia/", fix, expect=201)
        self.assertEqual([row["corrected"] for row in data["entries"] if row["kind"] == "drug"], [True, False])
        self.ot(self.other_doctor, "post", path + "anaesthesia/", fix, expect=409)
        with self.assertRaises(AppendOnlyError):
            TheatreEntry.objects.update(text="x")

    def test_recovery_and_the_return_to_the_ward(self):
        admission = self.admit()
        operation = self.recovering(self.book(admission.patient))
        self.assertEqual(operation.admission, admission)
        path = f"operations/{operation.pk}/"
        self.ot(self.nurse, "post", path + "recovery/", {"kind": "readings", "pulse": 80, "bp_systolic": 120, "bp_diastolic": 80}, expect=201)
        self.ot(self.nurse, "post", path + "recovery/", {"kind": "assessment", "text": "x"}, expect=400)
        with self.assertRaisesRegex(ipd.IpdConflict, "still in the operating theatre"):
            self.leave(admission)
        for body in ({"destination": "home"}, {"destination": "emergency"}, {"destination": "ward", "handed_to": ""},
                     {"destination": "ward", "condition": ""}):
            with self.subTest(body):
                self.ot(self.nurse, "post", path + "return/", {"condition": "Awake", "handed_to": "Nurse", **body}, expect=400)
        data = self.ot(self.nurse, "post", path + "return/", {"destination": "ward", "condition": "Awake", "handed_to": "Nurse"})
        self.assertEqual((data["status"], data["return_record"]["destination"], data["bed"]["code"]), ("completed", "ward", "A"))
        self.ot(self.nurse, "post", path + "recovery/", {"kind": "event", "text": "x"}, expect=409)
        self.leave(admission)

    def test_an_admission_with_an_operation_is_not_a_mistake(self):
        admission = self.admit()
        self.bring_to(self.book(admission.patient), "sign_in")
        with self.assertRaisesRegex(ipd.IpdConflict, "already recorded"):
            ipd.cancel_admission(facility=self.facility, admission_id=admission.pk, reason="x", user=self.nurse)

    def test_a_patient_who_is_not_admitted_goes_home_and_a_death_is_recorded(self):
        day_case = self.recovering()
        for destination in ("ward", "icu", "emergency"):
            with self.assertRaises(OtError):
                self.finish(day_case, destination)
        self.assertEqual(self.finish(day_case).status, "completed")
        died = self.recovering(self.book(self.patient("Second Example")))
        self.assertEqual(self.finish(died, "died", handed_to="").return_record.destination, "died")

    def test_operation_note_is_the_surgeons_versioned_and_locked_by_signing(self):
        operation = self.recovering()
        path = f"operations/{operation.pk}/note/"
        self.ot(self.other_doctor, "put", path, {"version": 0, **NOTE}, expect=400)
        self.assertEqual(self.ot(self.doctor, "put", path, {"version": 0, "performed": "Draft words"})["version"], 1)
        hidden = self.ot(self.other_doctor, "get", path)
        self.assertEqual((hidden["sections"], hidden["can_write"], hidden["version"]), (None, False, 1))
        self.ot(self.doctor, "put", path, {"version": 0, **NOTE}, expect=409)
        self.ot(self.doctor, "post", path + "sign/", {"version": 1}, expect=400)  # findings are missing
        self.ot(self.doctor, "post", path + "addenda/", {"text": "x"}, expect=409)
        self.ot(self.doctor, "put", path, {"version": 1, **NOTE})
        self.assertEqual(self.ot(self.doctor, "post", path + "sign/", {"version": 2})["signed_by_name"], "Synthetic doctor")
        self.ot(self.doctor, "put", path, {"version": 2, **NOTE}, expect=409)
        self.ot(self.doctor, "post", path + "addenda/", {"text": "Pathology sent"})
        seen = self.ot(self.nurse, "get", path)
        self.assertEqual((seen["sections"]["findings"], len(seen["addenda"])), ("As expected", 1))

    def test_another_doctor_takes_over_with_a_reason(self):
        operation = self.book()
        with self.assertRaises(OtConflict):
            services.take_over(**self.one(operation, self.third_doctor), theatre_role="surgeon", reason="x")
        self.recovering(operation)
        path = f"operations/{operation.pk}/team/"
        self.ot(self.third_doctor, "post", path, {"theatre_role": "surgeon", "reason": ""}, expect=400)
        self.ot(self.other_doctor, "post", path, {"theatre_role": "surgeon", "reason": "x"}, expect=400)  # is the anaesthetist
        data = self.ot(self.third_doctor, "post", path, {"theatre_role": "surgeon", "reason": "Surgeon left"})
        self.assertTrue(data["is_surgeon"])
        self.sign_note(operation, self.third_doctor)
        self.ot(self.doctor, "post", path, {"theatre_role": "surgeon", "reason": "x"}, expect=409)


class ImplantTests(OtBase, TestCase):
    def setUp(self):
        super().setUp()
        self.item = InventoryItem.objects.create(facility=self.facility, sku="SYN-PLATE", name="Stock plate", category="implant")
        self.batch = StockBatch.objects.create(
            facility=self.facility, item=self.item, batch_no="LOT-77", serial_no="SER-9", expiry_date=timezone.localdate() + timedelta(days=9))
        self.operation = self.bring_to(self.book(), "time_out")
        self.path = f"operations/{self.operation.pk}/implants/"

    def test_an_implant_is_traceable_and_charged_once(self):
        self.ot(self.nurse, "post", self.path, {"name": "Screw", "body_site": "Arm"}, expect=400)
        self.ot(self.nurse, "post", self.path, {"name": "Screw", "batch_no": "B"}, expect=400)
        self.ot(self.nurse, "post", self.path, {"name": "Screw", "serial_no": "S", "body_site": "Arm", "quantity": 2}, expect=400)
        old = {"name": "Screw", "batch_no": "B", "body_site": "Arm", "expiry_date": timezone.localdate() - timedelta(days=1)}
        self.assertIn("expired", self.ot(self.nurse, "post", self.path, old, expect=400)["detail"])
        self.ot(self.nurse, "post", self.path, {"name": "Screw", "batch_no": "B", "body_site": "Arm", "quantity": 3}, expect=201)
        charge = PendingCharge.objects.get()
        self.assertEqual((charge.service_code, charge.quantity, charge.unit_price), ("OT-IMPLANT", 3, None))

    def test_a_stock_batch_fills_the_details_and_moves_no_stock(self):
        found = self.ot(self.nurse, "get", "implant-batches/?q=lot-7")
        self.assertEqual([row["id"] for row in found], [str(self.batch.pk)])
        row = self.ot(self.nurse, "post", self.path, {"batch_id": self.batch.pk, "body_site": "Arm"}, expect=201)["implants"][0]
        self.assertEqual((row["name"], row["batch_no"], row["serial_no"], row["from_stores"]), ("Stock plate", "LOT-77", "SER-9", True))
        self.assertEqual(PendingCharge.objects.get().service_code, "OT-IMPLANT-SYN-PLATE")
        self.assertFalse(StockLedger.objects.exists())
        self.ot(self.nurse, "post", self.path, {"batch_id": uuid4(), "body_site": "Arm"}, expect=400)
        self.assertIn("serial number is already", self.ot(
            self.nurse, "post", self.path, {"batch_id": self.batch.pk, "body_site": "Arm"}, expect=409)["detail"])
        set_module_enabled(self.facility, "stores", False)
        self.assertEqual(self.ot(self.nurse, "get", "implant-batches/?q=lot-7"), [])

    def test_a_correction_replaces_the_charge_unless_it_is_already_billed(self):
        first = self.implant(self.operation)
        with self.assertRaisesRegex(OtError, "wrong with"):
            self.implant(self.operation, corrects_id=first.pk)
        second = self.implant(self.operation, quantity=2, note="Two were used", corrects_id=first.pk)
        self.assertEqual(list(PendingCharge.objects.order_by("created_at").values_list("status", "quantity")),
                         [("cancelled", 1), ("pending", 2)])
        mark_billed(facility=self.facility, charge_id=PendingCharge.objects.get(status="pending").pk, reference="INV-1")
        self.implant(self.operation, quantity=0, note="Not implanted", corrects_id=second.pk)
        self.assertEqual(sorted(PendingCharge.objects.values_list("status", flat=True)), ["billed", "cancelled"])
        self.assertTrue(SecurityAuditEvent.objects.filter(metadata__earlier_charge_already_billed=True).exists())
        self.assertEqual(self.ot(self.admin, "get", "recall/?q=SYN-B1")["implants"], [])
        with self.assertRaises(OtConflict):
            self.implant(self.operation, note="x", corrects_id=first.pk)

    def test_recall_finds_every_patient_and_says_when_some_are_hidden(self):
        self.implant(self.operation)
        self.implant(self.operation, batch_no="", serial_no="xyz-syn-b1-2")
        self.assertEqual(self.ot(self.admin, "get", "recall/?q=s", expect=400).keys(), {"q"})
        data = self.ot(self.admin, "get", "recall/?q=syn-b1")
        self.assertEqual((len(data["implants"]), data["hidden_count"]), (2, 0))
        self.assertEqual(data["implants"][0]["operation_number"], self.operation.number)
        # A merged record still leads to the patient, under the record in use.
        kept = self.patient("Kept Example")
        Patient.objects.filter(pk=self.operation.patient_id).update(status="merged", merged_into=kept)
        self.assertEqual({row["patient"]["name"] for row in self.ot(self.admin, "get", "recall/?q=syn-b1")["implants"]}, {"Kept Example"})
        Patient.objects.filter(pk=kept.pk).update(is_restricted=True)
        self.assertEqual(self.ot(self.admin, "get", "recall/?q=syn-b1"), {"implants": [], "hidden_count": 2})


class IsolationTests(OtBase, TestCase):
    def fill(self):
        """One row in every theatre table."""
        operation = self.recovering()
        services.add_entry(**self.one(operation), record="recovery", kind="event", text="x")
        self.implant(operation)
        self.finish(operation)
        self.sign_note(operation)
        services.add_note_addendum(**self.one(operation, self.doctor), text="x")
        return operation

    def assert_isolated(self, facility):
        operation = self.fill()
        doctor, nurse, admin = (self.staff(role[:4], role, facility) for role in ("Doctor", "Nurse", "Hospital administrator"))
        self.assertEqual(self.ot(nurse, "get", "operations/", facility=facility), [])
        self.assertEqual(self.ot(nurse, "get", f"operations/?search={operation.number}", facility=facility), [])
        self.assertEqual(self.ot(nurse, "get", "recall/?q=SYN-B1", facility=facility), {"implants": [], "hidden_count": 0})
        setup = self.ot(admin, "get", "setup/", facility=facility)
        self.assertEqual((setup["theatres"], setup["procedures"], setup["checklist"], setup["charge_rule"]), ([], [], [], None))
        one = f"operations/{operation.pk}/"
        entry = {"kind": "event", "text": "x"}
        calls = [
            (nurse, "get", one, None), (nurse, "get", one + "note/", None), (nurse, "post", one + "booking/", {"reason": "x"}),
            (nurse, "post", one + "cancel/", {"reason": "x"}), (doctor, "post", one + "team/", {"theatre_role": "surgeon", "reason": "x"}),
            (nurse, "post", one + "consents/", {"kind": "given"}), (nurse, "post", one + "checklists/", {"stage": "sign_in", "answers": []}),
            (nurse, "post", one + "leave-theatre/", {}), (doctor, "post", one + "anaesthesia/", entry),
            (nurse, "post", one + "recovery/", entry), (nurse, "post", one + "implants/", {"body_site": "x"}),
            (nurse, "post", one + "return/", {"destination": "home"}), (doctor, "put", one + "note/", {"version": 1}),
            (doctor, "post", one + "note/sign/", {"version": 1}), (doctor, "post", one + "note/addenda/", {"text": "x"}),
            *[(admin, "patch", f"{kind}/{row.pk}/", {"is_active": False}) for kind, row in (
                ("theatres", self.t1), ("procedures", self.procedure), ("checklist-lines", self.lines["pre_op"]))],
        ]
        for user, method, path, body in calls:
            with self.subTest(f"{method} {path}"):
                self.ot(user, method, path, body, expect=404, facility=facility)
        self.assertEqual(self.client_for(self.nurse, facility).get("/api/v1/ot/operations/").status_code, 403)

    def test_other_facility_of_the_same_group(self):
        facility = Facility.objects.create(code="E05", name="Branch", group_code="E05", tenant=self.tenant)
        ensure_facility_modules(facility)
        set_module_enabled(facility, "ot", True)
        self.assert_isolated(facility)

    def test_other_tenant(self):
        _, facility = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        set_module_enabled(facility, "ot", True)
        self.assert_isolated(facility)

    def test_staff_of_one_department_need_a_grant_for_the_patient(self):
        operation = self.book()
        ward_nurse = self.staff("wardnurse", "Nurse", department=self.er)
        self.assertEqual(self.ot(ward_nurse, "get", "operations/", HTTP_X_DEPARTMENT_CODE="ER"), [])
        self.ot(ward_nurse, "get", f"operations/{operation.pk}/", expect=404, HTTP_X_DEPARTMENT_CODE="ER")

    def test_manager_and_database_policy_hide_every_table_from_other_tenants(self):
        self.fill()
        other, _ = onboard_tenant(slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        assert_hidden(self, "ot", 15, other)


def assert_hidden(case, app, count, other):
    """Every table of the app has rows, and neither the manager nor PostgreSQL shows them to another tenant."""
    from django.apps import apps
    models = list(apps.get_app_config(app).get_models())
    case.assertEqual(len(models), count)
    with tenant_context(other):
        case.assertEqual([model.__name__ for model in models if model.objects.exists()], [])
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(
            "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'hms_rls_verify') "
            "THEN CREATE ROLE hms_rls_verify NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;")
        cursor.execute("GRANT USAGE ON SCHEMA public TO hms_rls_verify")
        for model in models:
            cursor.execute(f"GRANT SELECT ON {model._meta.db_table} TO hms_rls_verify")
        cursor.execute("SET LOCAL ROLE hms_rls_verify")
        for tenant, visible in ((case.tenant, True), (other, False)):
            cursor.execute("SELECT set_config('app.current_tenant_id', %s, true)", [str(tenant.pk)])
            for model in models:
                cursor.execute(f"SELECT count(*) FROM {model._meta.db_table}")
                case.assertEqual(cursor.fetchone()[0] > 0, visible, model.__name__)
        cursor.execute("RESET ROLE")
        cursor.execute("SELECT set_config('app.current_tenant_id', '', true)")
