"""Charts, medicines from order to dose, and shift handover."""
from datetime import datetime, time, timedelta
from uuid import uuid4

from django.test import TestCase
from django.utils import timezone

from apps.core.errors import AppendOnlyError
from apps.core.models import SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.core.tenants import onboard_tenant
from apps.emergency.tests_base import PASSWORD
from apps.identity.models import PractitionerProfile, RoleAssignment, User
from apps.ipd import nursing, services
from apps.ipd.models import DoseRecord, FluidEntry, MedicationOrder
from apps.ipd.tests_base import IpdBase
from apps.patients.models import Patient
from apps.stores.models import InventoryItem

SECOND = {"username": "E01-nurse2", "password": PASSWORD}


class WardBase(IpdBase):
    def setUp(self):
        super().setUp()
        yesterday = timezone.localdate() - timedelta(days=1)
        self.start = timezone.make_aware(datetime.combine(yesterday, time(7)))
        self.admission = self.admit(now=self.start)
        self.path = f"admissions/{self.admission.pk}/"


class ChartTests(WardBase, TestCase):
    def test_vitals_and_notes(self):
        self.ward_api(self.nurse, "post", self.path + "vitals/", {"pulse": 400}, expect=400)
        self.ward_api(self.nurse, "post", self.path + "vitals/", {"pulse": 90}, expect=201)
        self.assertEqual(self.ward_api(self.doctor, "get", self.path + "vitals/")[0]["recorded_by_name"], "Synthetic nurse")
        self.ward_api(self.nurse, "post", self.path + "notes/", {"text": " "}, expect=400)
        self.ward_api(self.nurse, "post", self.path + "notes/", {"text": "Slept well"}, expect=201)
        self.assertEqual([row["text"] for row in self.ward_api(self.doctor, "get", self.path + "notes/")], ["Slept well"])
        self.assertEqual(self.ipd(self.doctor, "get", self.path + "rounds/"), [])

    def test_fluid_balance_leaves_out_corrected_and_withdrawn_entries(self):
        path = self.path + "fluids/"

        def add(expect=201, **body):
            return self.ward_api(self.nurse, "post", path, {"direction": "in", "kind": "oral", **body}, expect=expect)

        add(volume_ml=500)
        add(volume_ml=200, direction="out", kind="urine", at=self.start)
        wrong = add(volume_ml=9000, direction="out", kind="urine")["entries"][0]["id"]
        add(expect=400)
        add(expect=400, volume_ml=5, at=self.start - timedelta(days=1))
        add(expect=400, volume_ml=900, direction="out", kind="urine", corrects_id=wrong)
        chart = add(volume_ml=900, direction="out", kind="urine", corrects_id=wrong, note="Typed a zero too many")
        self.assertEqual(chart["whole_stay"], {"intake": 500, "output": 1100, "balance": -600})
        self.assertEqual(chart["last_24_hours"]["output"], 900 if timezone.now() - self.start > timedelta(hours=24) else 1100)
        latest = next(row["id"] for row in chart["entries"] if row["volume_ml"] == 900)
        add(expect=409, volume_ml=1, corrects_id=wrong, note="x")
        chart = add(direction="out", kind="urine", corrects_id=latest, note="Other patient")
        self.assertEqual(chart["whole_stay"]["output"], 200)
        with self.assertRaises(AppendOnlyError):
            FluidEntry.objects.first().delete()

    def test_shift_handover_is_acknowledged_by_another_nurse(self):
        other = self.admit(self.patient("Second Example"), self.c)
        body = {"ward_id": self.med.pk, "shift": "Night", "summary": "Quiet",
                "items": [{"admission_id": self.admission.pk, "note": "Watch the drip"}]}
        for change in ({"summary": " "}, {"ward_id": uuid4()}, {"items": [*body["items"], *body["items"]]},
                       {"items": [{"admission_id": other.pk, "note": "On another ward"}]}):
            self.ward_api(self.nurse, "post", "handovers/", {**body, **change}, expect=400)
        row = self.ward_api(self.nurse, "post", "handovers/", body, expect=201)
        self.assertEqual((row["is_mine"], row["acknowledgement"], row["items"][0]["note"]), (True, None, "Watch the drip"))
        path = f"handovers/{row['id']}/acknowledge/"
        self.ward_api(self.nurse, "post", path, {}, expect=400)
        done = self.ward_api(self.nurse2, "post", path, {"note": "Received"})
        self.assertEqual(done["acknowledgement"]["recorded_by_name"], "Synthetic nurse2")
        self.ward_api(self.nurse2, "post", path, {}, expect=409)
        Patient.objects.filter(pk=self.admission.patient_id).update(is_restricted=True)
        listed = self.ward_api(self.nurse2, "get", f"handovers/?ward={self.med.pk}")[0]
        self.assertEqual((listed["items"], listed["hidden_count"]), ([], 1))
        self.assertEqual(self.ward_api(self.nurse2, "get", f"handovers/?ward={self.icu.pk}"), [])


class OrderTests(WardBase, TestCase):
    body = {"drug_name": "Synthetic medicine", "dose": "500 mg", "route": "oral", "schedule": "times", "dose_times": ["20:00", "08:00"]}

    def post(self, user=None, expect=201, **changes):
        return self.ward_api(user or self.doctor, "post", self.path + "orders/", {**self.body, **changes}, expect=expect)

    def test_only_the_treating_doctor_orders_and_any_doctor_stops(self):
        for user in (self.nurse, self.other_doctor):
            self.post(user=user, expect=400)
        order = self.post()
        self.assertEqual((order["dose_times"], order["prescriber_registration_no"]), (["08:00", "20:00"], "SYN-E01-doctor"))
        path = f"orders/{order['id']}/stop/"
        self.ward_api(self.nurse, "post", path, {"reason": "x"}, expect=400)
        self.ward_api(self.other_doctor, "post", path, {}, expect=400)
        stopped = self.ward_api(self.other_doctor, "post", path, {"reason": "Rash"})
        self.assertEqual((stopped["status"], stopped["stopped_by_name"]), ("stopped", "Synthetic doctor2"))
        self.ward_api(self.doctor, "post", path, {"reason": "x"}, expect=409)

    def test_the_system_never_guesses_times_or_instructions(self):
        now = timezone.now()
        for change in ({"dose_times": []}, {"dose_times": ["08:00", "08:00"]}, {"dose_times": ["25:00"]}, {"schedule": "once"},
                       {"schedule": "as_needed", "dose_times": []}, {"drug_name": " "}, {"dose": " "}, {"route": "guess"},
                       {"starts_at": self.start - timedelta(days=1)}, {"ends_at": now - timedelta(hours=1)}, {"item_id": uuid4()}):
            with self.subTest(change):
                self.post(expect=400, **change)
        self.assertFalse(MedicationOrder.objects.exists())

    def test_stock_item_decides_high_alert_and_controlled(self):
        set_module_enabled(self.facility, "stores", True)
        items = {name: InventoryItem.objects.create(facility=self.facility, sku=name, name=f"Synthetic {name}", category=category, **flags)
                 for name, category, flags in (("alert", "drug", {"is_high_alert": True}), ("opioid", "drug", {"is_narcotic": True}),
                                               ("gauze", "consumable", {}))}
        found = self.ward_api(self.doctor, "get", "drug-items/?q=synth")
        self.assertEqual([(row["name"], row["is_high_alert"]) for row in found], [("Synthetic alert", True), ("Synthetic opioid", False)])
        self.assertTrue(self.post(item_id=items["alert"].pk)["is_high_alert"])
        self.post(item_id=items["gauze"].pk, expect=400)
        PractitionerProfile.objects.filter(pk=self.doctor_profile.pk).update(registration_no=" ")
        self.assertIn("registration number", self.post(item_id=items["opioid"].pk, expect=400)["detail"])
        self.post(is_controlled=True, expect=400)
        set_module_enabled(self.facility, "stores", False)
        self.assertEqual(self.ward_api(self.doctor, "get", "drug-items/?q=synth"), [])


class DoseTests(WardBase, TestCase):
    def setUp(self):
        super().setUp()
        self.today = timezone.localdate()
        self.scheduled = self.order(self.admission, schedule="times", dose_times=["08:00"], starts_at=self.start)
        self.slot = self.at(self.today - timedelta(days=1), 8)

    def at(self, day, hour):
        return timezone.make_aware(datetime.combine(day, time(hour)))

    def post(self, order=None, expect=201, user=None, **body):
        order = order or self.scheduled
        return self.ward_api(user or self.nurse, "post", f"orders/{order.pk}/doses/", {
            "outcome": "given", "seen_records": order.doses.count(), **body}, expect=expect)

    def test_a_scheduled_dose_is_given_once(self):
        for change in ({}, {"scheduled_for": self.slot + timedelta(hours=1)}, {"scheduled_for": self.at(self.today + timedelta(days=3), 8)},
                       {"scheduled_for": self.slot, "acted_at": timezone.now() + timedelta(hours=1)}):
            self.post(expect=400, **change)
        data = self.post(scheduled_for=self.slot, acted_at=self.slot)
        self.assertEqual((data["dose_given"], data["recorded_by_name"]), ("1 tablet", "Synthetic nurse"))
        self.assertIn("already recorded", self.post(expect=409, scheduled_for=self.slot)["detail"])
        self.assertIn("Reload", self.post(expect=409, seen_records=0, scheduled_for=self.at(self.today, 8))["detail"])
        chart = self.ward_api(self.nurse, "get", f"{self.path}mar/?date={self.today - timedelta(days=1)}")
        self.assertEqual([(row["outcome"], row["is_due"]) for row in chart["orders"][0]["slots"]], [("given", False)])

    def test_a_dose_not_given_needs_a_reason_and_may_be_given_later_after_a_hold(self):
        for outcome in ("held", "refused", "missed"):
            self.post(expect=400, outcome=outcome, scheduled_for=self.slot)
        self.post(expect=400, outcome="held", reason="x", dose_given="1", scheduled_for=self.slot)
        self.post(outcome="held", reason="Fasting", scheduled_for=self.slot)
        self.post(outcome="refused", reason="Nausea", scheduled_for=self.slot)
        self.post(scheduled_for=self.slot)
        self.post(expect=409, outcome="missed", reason="x", scheduled_for=self.slot)

    def test_records_are_corrected_never_edited(self):
        wrong = self.post(scheduled_for=self.slot)
        self.post(expect=400, outcome="error", reason="No record named", scheduled_for=self.slot)
        self.post(expect=400, outcome="error", corrects_id=wrong["id"])
        self.post(expect=400, outcome="error", reason="x", corrects_id=uuid4())
        self.post(outcome="error", reason="Other patient", corrects_id=wrong["id"])
        self.post(expect=409, outcome="error", reason="x", corrects_id=wrong["id"])
        self.post(scheduled_for=self.slot)
        self.assertEqual(DoseRecord.objects.count(), 3)
        for change in (DoseRecord.objects.first().save, DoseRecord.objects.all().delete):
            with self.assertRaises(AppendOnlyError):
                change()

    def test_a_correction_cannot_create_a_second_given_dose(self):
        held = self.post(outcome="held", reason="Fasting", scheduled_for=self.slot)
        self.post(scheduled_for=self.slot)
        self.post(expect=409, reason="It was given", corrects_id=held["id"])

    def test_one_time_and_as_needed_orders(self):
        once = self.order(self.admission)
        self.assertEqual(self.ward_api(self.nurse, "get", "worklist/")["patients"][0]["doses_due"] >= 1, True)
        self.post(once, expect=400, scheduled_for=self.slot)
        self.post(once)
        self.post(once, expect=409)
        needed = self.order(self.admission, schedule="as_needed", instructions="For pain, at most every 6 hours")
        self.post(needed)
        self.post(needed, expect=409, seen_records=0)
        self.post(needed)

    def test_no_dose_is_given_before_the_start_or_after_the_stop(self):
        late = self.order(self.admission)
        self.post(late, expect=400, acted_at=self.start)
        nursing.stop_order(facility=self.facility, order_id=late.pk, reason="Rash", user=self.doctor)
        self.assertIn("already ended", self.post(late, expect=409)["detail"])

    def test_after_discharge_only_corrections_are_accepted(self):
        dose = self.post(scheduled_for=self.slot)
        self.leave(self.admission)
        self.post(expect=409, scheduled_for=self.at(self.today, 8))
        self.post(outcome="error", reason="Other patient", corrects_id=dose["id"])

    def test_high_alert_dose_needs_a_second_nurse_with_their_own_password(self):
        order = self.order(self.admission, is_high_alert=True)
        self.assertIn("second nurse", self.post(order, expect=400)["detail"])
        refused = [{**SECOND, "password": "wrong"}, {**SECOND, "username": "nobody"}, {"username": "E01-nurse", "password": PASSWORD},
                   {"username": "E01-desk", "password": PASSWORD}, {"username": "E01-doctor", "password": PASSWORD}]
        answers = {self.post(order, expect=400, second_nurse=nurse)["detail"] for nurse in refused}
        self.assertEqual(len(answers), 1)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="nursing.dose.second_nurse_refused", result="failure").count(), 5)
        User.objects.filter(username="E01-nurse2").update(is_active=False)
        self.post(order, expect=400, second_nurse=SECOND)
        User.objects.filter(username="E01-nurse2").update(is_active=True)
        self.assertFalse(DoseRecord.objects.exists())
        data = self.post(order, second_nurse=SECOND)
        self.assertEqual((data["recorded_by_name"], data["verified_by_name"]), ("Synthetic nurse", "Synthetic nurse2"))
        self.assertNotIn(PASSWORD, str(data) + str(list(SecurityAuditEvent.objects.values_list("metadata", flat=True))))

    def test_the_second_nurse_may_come_from_any_department_of_this_hospital_only(self):
        order = self.order(self.admission, is_high_alert=True)
        other_ward = self.staff("er-nurse", "Nurse", department=self.er)
        self.staff("er-desk", "Front office", department=self.er)
        _, elsewhere = onboard_tenant(
            slug="er-b", name="ER B", plan_code="growth", facility_code="E02", facility_name="ER B")
        self.staff("nurse", "Nurse", facility=elsewhere)
        for username in ("E01-er-desk", "E02-nurse"):
            self.post(order, expect=400, second_nurse={"username": username, "password": PASSWORD})
        second = {"username": other_ward.username, "password": PASSWORD}
        self.assertEqual(self.post(order, second_nurse=second)["verified_by_name"], "Synthetic er-nurse")
        role = RoleAssignment.objects.get(user=other_ward)
        role.revoked_at, role.revoked_by = timezone.now(), self.admin
        role.save()
        self.post(self.order(self.admission, is_high_alert=True), expect=400, second_nurse=second)

    def test_guessing_a_colleagues_password_is_limited(self):
        order = self.order(self.admission, is_high_alert=True)
        for _ in range(10):
            self.post(order, expect=400, second_nurse={**SECOND, "password": "wrong"})
        self.post(order, expect=429, second_nurse=SECOND)
        self.post(expect=201, scheduled_for=self.slot)  # ordinary doses are not limited

    def test_holding_a_high_alert_dose_needs_no_second_nurse_but_correcting_to_given_does(self):
        order = self.order(self.admission, is_high_alert=True)
        held = self.post(order, outcome="held", reason="Low reading")
        self.post(order, expect=400, reason="It was given", corrects_id=held["id"])
        self.post(order, reason="It was given", corrects_id=held["id"], second_nurse=SECOND)

    def test_an_item_marked_high_alert_after_the_order_counts_too(self):
        item = InventoryItem.objects.create(facility=self.facility, sku="X", name="Synthetic X", category="drug")
        order = self.order(self.admission, item_id=item.pk)
        InventoryItem.objects.filter(pk=item.pk).update(is_high_alert=True)
        self.post(order, expect=400)
        self.assertTrue(self.ward_api(self.nurse, "get", self.path + "mar/")["orders"][1]["needs_second_nurse"])

    def test_worklist_and_chart_show_doses_waiting(self):
        now = timezone.now()
        expected = 1 + (self.at(self.today, 8) <= now)
        row = self.ward_api(self.nurse, "get", f"worklist/?ward={self.med.pk}")["patients"][0]
        self.assertEqual((row["doses_due"], row["last_vitals_at"]), (expected, None))
        self.assertEqual(self.ward_api(self.nurse, "get", f"worklist/?ward={self.icu.pk}")["patients"], [])
        chart = self.ward_api(self.nurse, "get", self.path + "mar/")
        self.assertEqual((chart["date"], len(chart["orders"][0]["overdue"])), (str(self.today), 1))
        self.post(scheduled_for=self.slot)
        self.assertEqual(self.ward_api(self.nurse, "get", self.path + "mar/")["orders"][0]["overdue"], [])

    def test_pharmacy_hook_runs_for_given_doses_only(self):
        from unittest.mock import patch
        with patch("apps.ipd.nursing.pharmacy_dispensing_hook") as hook:
            self.post(outcome="held", reason="Fasting", scheduled_for=self.slot)
            hook.assert_not_called()
            self.post(scheduled_for=self.slot)
            hook.assert_called_once()


class OrderAfterHandoverTests(WardBase, TestCase):
    def test_the_new_treating_doctor_orders(self):
        services.take_over(facility=self.facility, admission_id=self.admission.pk, reason="Shift", user=self.other_doctor)
        with self.assertRaisesRegex(services.IpdError, "treating doctor"):
            self.order(self.admission)
        self.order(self.admission, user=self.other_doctor)
