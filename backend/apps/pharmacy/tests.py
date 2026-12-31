"""Pharmacy dispensing, safety checks, returns and access. All names and limits are made up."""
import datetime as dt
import uuid
from datetime import date
from decimal import Decimal

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.db import DatabaseError, connection, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.charges.models import PendingCharge
from apps.charges.services import mark_billed
from apps.core.errors import AppendOnlyError
from apps.core.models import Facility, SecurityAuditEvent
from apps.core.modules import ensure_facility_modules, set_module_enabled
from apps.core.tenant_context import tenant_context
from apps.core.tenants import onboard_tenant
from apps.emr import services as emr
from apps.emr.models import Encounter, Prescription, Vitals
from apps.emr.selectors import encounter_for_walk_in_ticket
from apps.emr.tests import WalkInEncounterBase
from apps.identity.models import ModulePermission, RoleAssignment, RolePermission, StaffProfile, User
from apps.patients.models import Patient
from apps.stores.models import InventoryItem, StockBatch, StockLedger, Store
from apps.stores.selectors import stock_on_hand
from apps.stores.services import post_movement

from .models import (
    ControlledDrugRegister, Dispense, DispenseLine, DispenseReturn, PatientAllergy, PrescriptionFulfilment, SafetyOverride,
)

PASSWORD = "Synthetic-witness-pass-9"
BASE = "/api/v1/pharmacy/"


def rx_line(name="Demodol", **changes):
    return {"drug_name": name, "strength": "500 mg", "form": "tablet", "dose": "1 tablet", "route": "oral",
            "frequency": "TDS", "duration_days": 5, "quantity": 15, "instructions": "", "controlled": False, **changes}


class PharmacyFixture:
    """Mixed into TestCase and TransactionTestCase. Needs self.facility, self.doctor and self.sita."""

    def build_pharmacy(self):
        cache.clear()
        set_module_enabled(self.facility, "emr", True)
        self.pharmacist = self.staff("pharma-1", "Pharmacist")
        self.second = self.staff("pharma-2", "Pharmacist")
        self.store = Store.objects.create(facility=self.facility, code="PHM", name="OP Pharmacy", kind="pharmacy")
        self.item = self.make_item("DEM-500", "Demodol 500mg", "demodol")
        self.today = timezone.localdate()
        self.late = self.stock(self.item, "LATE", "100", days=300, mrp="3.00")
        self.early = self.stock(self.item, "EARLY", "10", days=60, mrp="2.50")
        self.client = self.api(self.pharmacist)

    def staff(self, username, role, facility=None, **assignment):
        """role: the name of a default role, or a Group."""
        facility = facility or self.facility
        user = User.objects.create_user(username=username, password=PASSWORD)
        StaffProfile.objects.create(staff_code=username.upper(), full_name=username, user=user, facility=facility)
        RoleAssignment.objects.create(user=user, group=role if isinstance(role, Group) else Group.objects.get(name=role), facility=facility,
                                      **{"valid_from": timezone.localdate(), **assignment})
        return user

    def api(self, user, facility=None):
        client = APIClient()
        client.force_authenticate(user)
        client.credentials(HTTP_X_FACILITY_CODE=(facility or self.facility).code)
        return client

    def make_item(self, sku, name, generic="", facility=None, **extra):
        return InventoryItem.objects.create(facility=facility or self.facility, sku=sku, name=name, generic_name=generic,
                                            category="drug", issue_unit="Tab", **extra)

    def stock(self, item, batch_no, qty, days=300, mrp="2.00", store=None):
        batch = StockBatch.objects.create(facility=item.facility, item=item, batch_no=batch_no, mrp=Decimal(mrp),
                                          expiry_date=timezone.localdate() + dt.timedelta(days=days))
        post_movement(facility=item.facility, store=store or self.store, item=item, batch=batch, movement_type="grn",
                      qty_delta=Decimal(qty), unit_cost=Decimal("1"), reference_type="grn", reference_id="GRN-T", reason="",
                      actor=None)
        return batch

    def balance(self, item, store=None):
        return sum(Decimal(row["qty_on_hand"]) for row in stock_on_hand(
            self.facility, store=store or self.store, item=item, include_expired=True))

    def prescribe(self, *items, patient=None):
        patient = patient or self.sita
        encounter = Encounter.objects.filter(patient=patient).first() or encounter_for_walk_in_ticket(self.issue(patient).pk)
        return emr.issue_prescription(encounter.pk, practitioner_id=self.doctor.pk, items=list(items) or [rx_line()],
                                      now=timezone.now())

    def line(self, rx, index=0, item=None, quantity="5", **extra):
        return {"prescription_item_id": rx.items.order_by("line_no")[index].pk, "item_id": str((item or self.item).pk),
                "quantity": quantity, "prescribed_units_each": "1", **extra}

    def dispense(self, rx, *lines, client=None, **extra):
        body = {"store_id": str(self.store.pk), "request_id": str(uuid.uuid4()), "lines": list(lines) or [self.line(rx)], **extra}
        return (client or self.client).post(f"{BASE}prescriptions/{rx.pk}/dispense/", body, format="json")

    def check(self, rx, *lines):
        return self.client.post(f"{BASE}prescriptions/{rx.pk}/check/",
                                {"store_id": str(self.store.pk), "lines": list(lines) or [self.line(rx)]}, format="json")

    def give_back(self, line, quantity, resaleable=True, client=None, **extra):
        body = {"request_id": str(uuid.uuid4()), "quantity": quantity, "is_resaleable": resaleable, "reason": "Not needed", **extra}
        return (client or self.client).post(f"{BASE}dispense-lines/{line.pk}/returns/", body, format="json")

    def signed(self, user=None):
        return {"username": (user or self.second).username, "password": PASSWORD}


class PharmacyBase(PharmacyFixture, WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.build_pharmacy()

    def assertRefused(self, response, text, code=400):
        self.assertEqual(response.status_code, code, response.content)
        self.assertIn(text, str(response.data["detail"] if "detail" in response.data else response.data))


class DispenseTests(PharmacyBase):
    def test_a_small_covers_number_is_pointed_out(self):
        rx = self.prescribe()
        notices = self.check(rx, self.line(rx, quantity="20", prescribed_units_each="0.5")).data["lines"][0]["notices"]
        self.assertTrue(any("20 Tab" in note and "10" in note for note in notices), notices)
        self.assertFalse(any("covers" in note for note in self.check(rx, self.line(rx)).data["lines"][0]["notices"]))

    def test_fefo_split_prices_and_charges(self):
        rx = self.prescribe()
        response = self.dispense(rx, self.line(rx, quantity="15"))
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.data["state"], "completed")
        lines = {row.batch.batch_no: row for row in DispenseLine.objects.select_related("batch", "charge")}
        self.assertEqual({k: (v.quantity, v.unit_price) for k, v in lines.items()},
                         {"EARLY": (Decimal("10"), Decimal("2.50")), "LATE": (Decimal("5"), Decimal("3.00"))})
        for row in lines.values():
            self.assertEqual((row.charge.quantity, row.charge.unit_price, row.charge.service_code, row.charge.patient_id, row.charge.source_id),
                             (row.quantity, row.batch.mrp, "DEM-500", self.sita.pk, str(row.pk)))
        self.assertEqual(self.balance(self.item), 95)
        self.assertEqual(StockLedger.objects.filter(movement_type="dispense", reference_id=Dispense.objects.get().number).count(), 2)
        event = SecurityAuditEvent.objects.get(action="pharmacy.dispensed")
        self.assertNotIn("Sita", str(event.metadata))

    def test_batch_without_mrp_is_left_for_billing_to_price(self):
        item = self.make_item("NOP", "Nopricin")
        self.stock(item, "N1", "20", mrp="0")
        rx = self.prescribe(rx_line("Nopricin"))
        self.assertEqual(self.dispense(rx, self.line(rx, item=item)).status_code, 201)
        self.assertIsNone(PendingCharge.objects.get().unit_price)

    def test_partial_then_never_over_the_prescribed_quantity(self):
        rx = self.prescribe()
        first = self.dispense(rx, self.line(rx, quantity="6"))
        self.assertEqual((first.data["state"], first.data["lines"][0]["remaining"]), ("open", "9"))
        self.assertRefused(self.dispense(rx, self.line(rx, quantity="10")), "more than the 9 left")
        self.assertRefused(self.dispense(rx, self.line(rx), self.line(rx)), "once per hand-over")
        self.assertEqual(self.dispense(rx, self.line(rx, quantity="9")).data["state"], "completed")
        self.assertRefused(self.dispense(rx, self.line(rx, quantity="1")), "more than the 0 left")
        self.assertEqual(self.balance(self.item), 95)

    def test_a_bottle_counts_as_the_millilitres_it_holds(self):
        bottle = self.make_item("SYR", "Syrupol")
        self.stock(bottle, "S1", "50")
        rx = self.prescribe(rx_line("Syrupol", form="syrup", quantity=200, strength=""))
        self.assertRefused(self.dispense(rx, self.line(rx, item=bottle, quantity="3", prescribed_units_each="100")), "more than the 200 left")
        done = self.dispense(rx, self.line(rx, item=bottle, quantity="2", prescribed_units_each="100"))
        self.assertEqual(done.data["state"], "completed")
        self.assertEqual(self.dispense(rx, self.line(rx, item=bottle, prescribed_units_each="0")).status_code, 400)

    def test_one_sealed_pack_may_go_over_and_the_extra_is_recorded(self):
        bottle = self.make_item("SYR", "Syrupol")
        self.stock(bottle, "S1", "1", days=30)
        self.stock(bottle, "S2", "50")
        rx = self.prescribe(rx_line("Syrupol", form="syrup", quantity=150, strength=""))
        give = lambda quantity, each="100": self.line(rx, item=bottle, quantity=quantity, prescribed_units_each=each)  # noqa: E731
        self.assertRefused(self.dispense(rx, give("3")), "300 is more than the 150 left")      # a whole extra bottle
        self.assertRefused(self.dispense(rx, give("1.6")), "more than the 150 left")           # not a sealed pack
        self.assertTrue(any("50 more than prescribed" in note for note in self.check(rx, give("2")).data["lines"][0]["notices"]))
        done = self.dispense(rx, give("2"))
        self.assertEqual((done.status_code, done.data["state"], done.data["lines"][0]["remaining"]), (201, "completed", "0"))
        lines = {row.batch.batch_no: row.pack_excess for row in DispenseLine.objects.select_related("batch")}
        self.assertEqual(lines, {"S1": 0, "S2": 50})                                            # counted once
        self.assertEqual(SecurityAuditEvent.objects.get(action="pharmacy.dispensed").metadata["sealed_pack_excess"], 1)
        self.assertRefused(self.dispense(rx, give("1")), "more than the 0 left")
        last = DispenseLine.objects.get(batch__batch_no="S2")
        self.assertEqual(self.give_back(last, "1", dispense_again=True).data["lines"][0]["remaining"], "50")
        self.assertEqual(self.dispense(rx, give("1")).data["state"], "completed")

    def test_choosing_another_batch_needs_a_logged_reason(self):
        rx = self.prescribe()
        chosen = self.line(rx, batch_id=str(self.late.pk))
        self.assertRefused(self.dispense(rx, chosen), "EARLY expires first")
        self.assertTrue(self.check(rx, chosen).data["lines"][0]["needs_batch_reason"])
        self.assertEqual(self.dispense(rx, {**chosen, "batch_override_reason": "Blister damaged"}).status_code, 201)
        row = DispenseLine.objects.get()
        self.assertEqual((row.batch, row.batch_override_reason), (self.late, "Blister damaged"))
        self.assertEqual(StockLedger.objects.get(movement_type="dispense").reason, "Blister damaged")
        self.assertEqual(SecurityAuditEvent.objects.get(action="pharmacy.dispensed").metadata["batch_overrides"], 1)
        self.assertEqual(self.dispense(rx, self.line(rx, batch_id=str(self.early.pk))).status_code, 201)  # the FEFO batch itself

    def test_expired_and_foreign_batches_and_short_stock_are_refused(self):
        expired = self.stock(self.item, "OLD", "50", days=-1)
        other = self.make_item("OTH", "Otherol")
        foreign = self.stock(other, "O1", "5")
        rx = self.prescribe(rx_line(quantity=500))
        self.assertRefused(self.dispense(rx, self.line(rx, batch_id=str(expired.pk), batch_override_reason="Please")), "expired on")
        self.assertRefused(self.dispense(rx, self.line(rx, batch_id=str(foreign.pk))), "does not belong")
        self.assertRefused(self.dispense(rx, self.line(rx, quantity="111")), "Insufficient")   # 110 usable, 50 expired
        self.assertEqual(self.balance(self.item), 160)
        self.assertFalse(Dispense.objects.exists() or PendingCharge.objects.exists())

    def test_substitution_needs_a_reason_when_names_differ(self):
        rx = self.prescribe(rx_line("Brandex"))
        self.assertTrue(self.check(rx).data["lines"][0]["needs_substitution_reason"])
        self.assertRefused(self.dispense(rx), "reason for the substitution")
        self.assertEqual(self.dispense(rx, self.line(rx, substitution_reason="Same generic")).status_code, 201)
        row = DispenseLine.objects.get()
        self.assertEqual((row.is_substitution, row.substitution_reason), (True, "Same generic"))

    def test_only_active_medicines_of_this_facility_from_a_pharmacy_store(self):
        rx = self.prescribe()
        glove = InventoryItem.objects.create(facility=self.facility, sku="GLV", name="Demodol glove", category="consumable")
        self.assertRefused(self.dispense(rx, self.line(rx, item=glove)), "active medicine")
        ward = Store.objects.create(facility=self.facility, code="WRD", name="Ward", kind="ward")
        self.assertEqual(self.dispense(rx, store_id=str(ward.pk)).status_code, 404)

    def test_same_request_twice_dispenses_once(self):
        rx, request_id = self.prescribe(), str(uuid.uuid4())
        for _ in range(2):
            self.assertEqual(self.dispense(rx, request_id=request_id).status_code, 201)
        self.assertEqual((Dispense.objects.count(), self.balance(self.item)), (1, 105))
        other = self.prescribe(rx_line("Demodol", strength="250 mg"))
        self.assertRefused(self.dispense(other, request_id=request_id), "another prescription")

    def test_cancelled_prescription_cannot_be_dispensed_and_dispensed_one_cannot_be_cancelled(self):
        rx = self.prescribe()
        cancel = dict(encounter_id=rx.encounter_id, practitioner_id=self.doctor.pk, reason="Wrong drug")
        self.dispense(rx)
        with self.assertRaisesRegex(emr.EncounterError, "already dispensed"):
            emr.cancel_prescription(rx.pk, **cancel)
        self.assertEqual(self.give_back(DispenseLine.objects.get(), "5").status_code, 201)
        emr.cancel_prescription(rx.pk, **cancel)              # everything came back
        self.assertRefused(self.dispense(rx), "cancelled by the doctor")
        self.assertRefused(self.check(rx), "cancelled by the doctor")
        self.assertRefused(self.client.post(f"{BASE}prescriptions/{rx.pk}/close/", {"reason": "x"}, format="json"), "already finished")

    def test_close_the_rest(self):
        rx = self.prescribe()
        self.dispense(rx)
        url = f"{BASE}prescriptions/{rx.pk}/close/"
        self.assertEqual(self.client.post(url, {"reason": " "}, format="json").status_code, 400)
        self.assertEqual(self.client.post(url, {"reason": "Bought outside"}, format="json").data["state"], "closed")
        self.assertRefused(self.dispense(rx), "closed this prescription")
        self.assertEqual(self.client.get(f"{BASE}prescriptions/").data, [])

    def test_deceased_patient_gets_nothing(self):
        rx = self.prescribe()
        self.sita.status = Patient.Status.DECEASED
        self.sita.save()
        self.assertRefused(self.dispense(rx), "deceased")

    def test_bad_input_is_a_readable_400(self):
        rx = self.prescribe()
        for changes in ({"quantity": "0"}, {"quantity": "-1"}, {"quantity": "abc"}, {"quantity": "NaN"}, {"item_id": "x"},
                        {"prescription_item_id": 999999}, {"batch_id": str(uuid.uuid4())}):
            self.assertEqual(self.dispense(rx, {**self.line(rx), **changes}).status_code, 400, changes)
        self.assertEqual(self.dispense(rx, lines=[]).status_code, 400)


class ExpiryTests(PharmacyBase):
    def issued(self, rx, days_ago):
        Prescription.objects.filter(pk=rx.pk).update(issued_at=timezone.now() - dt.timedelta(days=days_ago))

    def listed(self, **query):
        return {row["id"]: row["state"] for row in self.client.get(f"{BASE}prescriptions/", {"days": 365, **query}).data}

    def test_ordinary_prescription_lasts_thirty_days(self):
        rx = self.prescribe()
        self.issued(rx, 30)
        self.assertEqual(self.listed(), {rx.pk: "waiting"})
        self.assertEqual(self.dispense(rx).status_code, 201)
        line = DispenseLine.objects.get()
        self.issued(rx, 31)
        self.assertRefused(self.dispense(rx), "expired after")
        self.assertRefused(self.check(rx), "expired after")
        self.assertEqual(self.listed(), {})
        self.assertEqual(self.listed(uhid=self.sita.uhid), {rx.pk: "expired"})      # at the desk it is explained, not missing
        self.assertEqual(self.listed(state="all"), {rx.pk: "expired"})
        self.assertEqual(self.give_back(line, "1").status_code, 201)                # returns still work

    def test_controlled_lines_last_seven_days_and_the_rest_thirty(self):
        rx = self.prescribe(rx_line(), rx_line("Controlex", controlled=True))
        only = self.prescribe(rx_line("Controlex", controlled=True), patient=self.ram)
        for row in (rx, only):
            self.issued(row, 7)
        self.assertEqual(self.listed(), {rx.pk: "waiting", only.pk: "waiting"})
        for row in (rx, only):
            self.issued(row, 8)
        self.assertEqual(self.listed(), {rx.pk: "waiting"})
        self.assertEqual(self.listed(state="all")[only.pk], "expired")
        detail = self.client.get(f"{BASE}prescriptions/{rx.pk}/").data["lines"]
        self.assertEqual([row["expired"] for row in detail], [False, True])
        why = {"controlled_mismatch_reason": "Phone"}
        self.assertRefused(self.dispense(rx, self.line(rx, index=1, **why), witness=self.signed()), "expired after")
        self.assertEqual(self.dispense(rx, self.line(rx)).status_code, 201)

    def test_stock_that_is_controlled_shortens_an_unflagged_prescription(self):
        drug = self.make_item("CTL-9", "Controlex 10mg", is_narcotic=True)
        self.stock(drug, "C9", "20")
        rx = self.prescribe(rx_line("Controlex", strength=""))
        self.issued(rx, 8)
        self.assertRefused(self.dispense(rx, self.line(rx, item=drug, controlled_mismatch_reason="Phone"), witness=self.signed()), "expired after")

    def test_finished_prescriptions_stay_finished(self):
        rx = self.prescribe()
        self.dispense(rx, self.line(rx, quantity="15"))
        self.issued(rx, 60)
        self.assertEqual(self.listed(state="all"), {rx.pk: "completed"})


class LookupTests(PharmacyBase):
    def test_uhid_lookup_and_worklist(self):
        rx, other = self.prescribe(), self.prescribe(patient=self.ram)
        rows = self.client.get(f"{BASE}prescriptions/", {"uhid": f" {self.sita.uhid.lower()} "})
        self.assertEqual([row["id"] for row in rows.data], [rx.pk])
        self.assertEqual({row["id"] for row in self.client.get(f"{BASE}prescriptions/").data}, {rx.pk, other.pk})
        self.assertRefused(self.client.get(f"{BASE}prescriptions/", {"uhid": "A01-1"}), "not a valid UHID")
        self.dispense(rx, self.line(rx, quantity="15"))
        self.assertEqual(self.client.get(f"{BASE}prescriptions/", {"uhid": self.sita.uhid}).data, [])
        done = self.client.get(f"{BASE}prescriptions/", {"uhid": self.sita.uhid, "state": "all"})
        self.assertEqual(done.data[0]["state"], "completed")

    def test_restricted_patients_stay_hidden(self):
        rx = self.prescribe()
        self.dispense(rx)
        line = DispenseLine.objects.get()
        self.sita.is_restricted = True
        self.sita.save()
        self.assertEqual(self.client.get(f"{BASE}prescriptions/", {"state": "all"}).data, [])
        self.assertEqual(self.client.get(f"{BASE}prescriptions/{rx.pk}/").status_code, 404)
        self.assertEqual(self.dispense(rx).status_code, 404)
        self.assertEqual(self.give_back(line, "1").status_code, 404)
        self.assertEqual(self.client.get(f"{BASE}allergies/", {"uhid": self.sita.uhid}).status_code, 404)

    def test_expiry_alerts_are_bucketed_for_pharmacy_stores(self):
        for name, days in (("X", -2), ("A", 30), ("B", 31), ("C", 90), ("D", 91)):
            self.stock(self.item, name, "1", days=days)
        ward = Store.objects.create(facility=self.facility, code="WRD", name="Ward", kind="ward")
        self.stock(self.item, "W", "1", days=5, store=ward)
        rows = self.client.get(f"{BASE}expiry-alerts/").data
        self.assertEqual({row["batch_no"]: row["bucket"] for row in rows}, {"X": "expired", "A": "30", "B": "60", "EARLY": "60", "C": "90"})

    def test_catalogue_shows_usable_batches_first_expiry_first(self):
        self.stock(self.item, "OLD", "5", days=-1)
        row, = self.client.get(f"{BASE}catalogue/", {"store_id": str(self.store.pk), "q": "demo"}).data
        self.assertEqual([b["batch_no"] for b in row["batches"]], ["EARLY", "LATE"])


class SafetyTests(PharmacyBase):
    def rule(self, kind, **data):
        response = self.client.post(f"{BASE}safety-rules/{kind}/", data, format="json")
        self.assertEqual(response.status_code, 201, response.content)
        return response.data["id"]

    def allergy(self, **data):
        return self.client.post(f"{BASE}allergies/", {"uhid": self.sita.uhid, **data}, format="json")

    def child(self, weight=None):
        Patient.objects.filter(pk=self.sita.pk).update(dob=self.today.replace(year=self.today.year - 5, day=1))
        if weight:
            encounter = Encounter.objects.get(patient=self.sita)
            Vitals.objects.create(encounter=encounter, taken_at=timezone.now(), weight_kg=Decimal(weight))

    def assertOverrideFlow(self, rx, kind, *lines):
        """Refused without a reason, allowed with one, and the reason is kept."""
        refused = self.dispense(rx, *lines)
        self.assertEqual(refused.status_code, 409, refused.content)
        self.assertEqual({alert["kind"] for alert in refused.data["alerts"]}, {kind})
        self.assertFalse(Dispense.objects.exists())
        overrides = [{"key": alert["key"], "reason": "Discussed with doctor"} for alert in refused.data["alerts"]]
        self.assertEqual(self.dispense(rx, *lines, overrides=overrides).status_code, 201)
        self.assertEqual(SafetyOverride.objects.filter(kind=kind, reason="Discussed with doctor").count(), len(overrides))
        self.assertIn(kind, SecurityAuditEvent.objects.get(action="pharmacy.dispensed").metadata["safety_overrides"])

    def test_nothing_configured_is_said_plainly_and_kept_with_the_dispense(self):
        rx = self.prescribe()
        checks = self.check(rx).data["checks"]
        self.assertEqual({k: v["status"] for k, v in checks.items()},
                         {"allergies": "not_recorded", "interactions": "not_configured", "paediatric_dose": "not_configured"})
        self.assertIn("NOT checked", checks["interactions"]["message"])
        self.dispense(rx)
        self.assertEqual(Dispense.objects.get().safety_checks["interactions"]["status"], "not_configured")

    def test_allergy_by_name(self):
        rx = self.prescribe()
        self.assertEqual(self.allergy(substance="DEMODOL", reaction="Rash", severity="severe").status_code, 201)
        self.assertOverrideFlow(rx, "allergy")

    def test_allergy_by_facility_group(self):
        self.allergy(substance="Examplins")
        rx = self.prescribe()
        self.assertEqual(self.check(rx).data["alerts"], [])
        self.rule("groups", group_name="Examplins", substance="demodol")
        self.assertEqual(len(self.check(rx).data["alerts"]), 1)

    def test_allergy_statements(self):
        self.assertEqual(self.allergy().status_code, 400)
        self.assertEqual(self.allergy(none_known=True).data["check"]["status"], "none_known")
        self.assertRefused(self.allergy(none_known=True), "already recorded")
        self.assertEqual(self.allergy(substance="Peanut").data["check"]["status"], "recorded")
        self.assertRefused(self.allergy(substance=" peanut"), "already recorded")
        self.assertRefused(self.allergy(none_known=True), "Retire them first")
        row = PatientAllergy.objects.get(substance="Peanut")
        url = f"{BASE}allergies/{row.pk}/retire/"
        self.assertEqual(self.client.post(url, {"reason": "Entered for the wrong patient"}, format="json").data["check"]["status"], "not_recorded")
        self.assertRefused(self.client.post(url, {"reason": "again"}, format="json"), "already retired")

    def test_allergy_of_a_merged_record_still_counts(self):
        old = self.make_patient("Old Example Rai")
        PatientAllergy.objects.create(facility=self.facility, patient=old, substance="Demodol")
        old.status, old.merged_into = Patient.Status.MERGED, self.sita
        old.save()
        self.assertEqual(self.check(self.prescribe()).data["alerts"][0]["kind"], "allergy")

    def test_interaction_within_and_across_prescriptions(self):
        self.rule("interactions", substance_a="Otherol", substance_b="demodol", message="Avoid together", source="Facility list")
        rx = self.prescribe(rx_line(), rx_line("Otherol"))
        self.assertOverrideFlow(rx, "interaction", self.line(rx))       # Otherol is only prescribed, not yet handed out
        later = self.prescribe(rx_line("Otherol", strength="1 mg"))
        other = self.make_item("OTH", "Otherol 1mg")
        self.assertEqual(len(self.check(later, self.line(later, item=other)).data["alerts"]), 1)
        type(rx).objects.filter(pk=rx.pk).update(issued_at=timezone.now() - dt.timedelta(days=40))
        # The hand-over today restarts the clock for the old course, so it is still current.
        self.assertEqual(len(self.check(later, self.line(later, item=other)).data["alerts"]), 1)

    def test_childs_dose_limit(self):
        self.rule("dose-limits", substance="demodol", under_age_years=12, unit="mg", max_single_dose="250", max_daily_dose="600", source="Facility list")
        rx = self.prescribe()
        self.assertEqual(self.check(rx).data["alerts"], [])              # an adult
        self.child()
        self.assertIn("Enter the size of one dose", self.check(rx).data["alerts"][0]["message"])
        self.assertEqual(self.check(rx, self.line(rx, dose_amount="200")).data["alerts"], [])
        self.assertIn("a day is above", self.check(rx, self.line(rx, dose_amount="201")).data["alerts"][0]["message"])
        self.assertOverrideFlow(rx, "dose", self.line(rx, dose_amount="500"))

    def test_childs_dose_per_kg_uses_the_visit_weight(self):
        self.rule("dose-limits", substance="demodol", under_age_years=12, unit="mg", per_kg=True, max_single_dose="10", source="Facility list")
        rx = self.prescribe()
        self.child()
        self.assertIn("no recorded weight", self.check(rx, self.line(rx, dose_amount="100")).data["alerts"][0]["message"])
        self.child(weight="20")
        self.assertEqual(self.check(rx, self.line(rx, dose_amount="200")).data["alerts"], [])
        self.assertIn("above the limit of 200 mg", self.check(rx, self.line(rx, dose_amount="201")).data["alerts"][0]["message"])

    def test_child_with_a_medicine_no_rule_covers(self):
        self.rule("dose-limits", substance="otherol", under_age_years=12, unit="mg", max_single_dose="1", source="Facility list")
        rx = self.prescribe()
        self.child()
        self.assertEqual(self.check(rx).data["checks"]["paediatric_dose"]["status"], "partial")

    def test_override_needs_its_permission(self):
        self.allergy(substance="Demodol")
        rx = self.prescribe()
        RolePermission.objects.filter(permission__code="pharmacy.override_safety").delete()
        key = self.check(rx).data["alerts"][0]["key"]
        self.assertRefused(self.dispense(rx, overrides=[{"key": key, "reason": "ok"}]), "not authorised to dispense despite")

    def test_rules_are_validated_and_retired_not_deleted(self):
        bad = [("interactions", {"substance_a": "A", "substance_b": " a", "message": "m", "source": "s"}),
               ("dose-limits", {"substance": "A", "under_age_years": 5, "unit": "mg", "source": "s"}), ("groups", {"group_name": "--", "substance": "x"})]
        for kind, data in bad:
            self.assertEqual(self.client.post(f"{BASE}safety-rules/{kind}/", data, format="json").status_code, 400, kind)
        self.assertEqual(self.client.post(f"{BASE}safety-rules/nope/", {}, format="json").status_code, 404)
        pk = self.rule("groups", group_name="G", substance="x")
        self.assertEqual(self.client.post(f"{BASE}safety-rules/groups/{pk}/retire/", {"reason": "Wrong"}, format="json").status_code, 204)
        self.assertEqual(self.client.get(f"{BASE}safety-rules/").data["groups"], [])


class ReturnTests(PharmacyBase):
    def setUp(self):
        super().setUp()
        self.rx = self.prescribe()
        self.dispense(self.rx, self.line(self.rx, quantity="10"))
        self.row = DispenseLine.objects.get()

    def live_charges(self):
        return [(c.quantity, c.unit_price) for c in PendingCharge.objects.filter(status="pending")]

    def test_part_returns_restock_and_replace_the_charge(self):
        response = self.give_back(self.row, "4")
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual((self.balance(self.item), self.live_charges()), (104, [(Decimal("6"), Decimal("2.50"))]))
        self.give_back(self.row, "5", resaleable=False)
        self.assertEqual((self.balance(self.item), self.live_charges()), (104, [(Decimal("1"), Decimal("2.50"))]))
        self.assertRefused(self.give_back(self.row, "2"), "1 left from this line")
        self.give_back(self.row, "1")
        self.assertEqual(self.live_charges(), [])
        self.assertRefused(self.give_back(self.row, "1"), "0 left from this line")
        # An ordinary return does not re-open the prescription.
        self.assertEqual(self.client.get(f"{BASE}prescriptions/{self.rx.pk}/").data["lines"][0]["remaining"], "5")

    def test_dispensing_mistake_can_be_dispensed_again(self):
        self.dispense(self.rx, self.line(self.rx, quantity="5"))
        self.assertEqual(self.give_back(self.row, "10", dispense_again=True).data["state"], "open")
        self.assertRefused(self.dispense(self.rx, self.line(self.rx, quantity="11")), "more than the 10 left")
        self.assertEqual(self.dispense(self.rx, self.line(self.rx, quantity="10")).data["state"], "completed")

    def test_expired_batch_cannot_go_back_on_the_shelf(self):
        StockBatch.objects.filter(pk=self.row.batch_id).update(expiry_date=self.today - dt.timedelta(days=1))
        self.assertRefused(self.give_back(self.row, "1"), "has expired")
        self.assertEqual(self.give_back(self.row, "1", resaleable=False).status_code, 201)

    def test_billed_medicine_is_refused(self):
        mark_billed(facility=self.facility, charge_id=self.row.charge_id, reference="INV-9")
        self.assertRefused(self.give_back(self.row, "1"), "Billing must refund it")
        self.assertFalse(DispenseReturn.objects.exists())
        self.assertEqual(self.balance(self.item), 100)

    def test_billed_medicine_return_auto_creates_credit_note_and_cashier_refund(self):
        from apps.billing import cashdesk, invoices, pricing
        from apps.billing.models import CreditNote, Invoice, Refund
        from apps.core.modules import set_module_enabled

        for code in ("billing", "cashier"):
            set_module_enabled(self.facility, code, True)
        billing_admin = self.staff("bill-admin-ret", "Hospital administrator")
        pricing.save_settings(
            facility=self.facility, user=billing_admin, legal_name="Synthetic Hospital", address="Road 1",
            tax_number="000000000", medicine_tax_id=None, discount_limit_percent=Decimal("10"),
            refund_limit=Decimal("500"), low_deposit_level=Decimal("2000"),
        )
        # First verify partial return on a DRAFT invoice keeps the draft updated automatically
        draft = invoices.create_draft(facility=self.facility, patient_id=self.sita.pk, user=billing_admin)
        self.assertEqual(draft.lines.get().quantity, Decimal("10.00"))
        self.assertEqual(self.give_back(self.row, "2").status_code, 201)
        draft.refresh_from_db()
        self.assertEqual(draft.lines.get().quantity, Decimal("8.00"))

        # Finalise and pay in full at cashier
        issued = invoices.finalise(facility=self.facility, invoice_id=draft.pk, version=draft.version, user=billing_admin)
        cashdesk.open_shift(facility=self.facility, counter="C1", opening_cash=Decimal("0"), user=billing_admin)
        cashdesk.take_payment(
            facility=self.facility, invoice_id=issued.pk,
            tenders=[{"method": "cash", "amount": issued.total}],
            key=str(uuid.uuid4()), user=billing_admin,
        )

        # Pharmacist (without billing.write) returns 3 more -> triggers linked CreditNote + Refund
        res = self.give_back(self.row, "3")
        self.assertEqual(res.status_code, 201, res.content)
        ret = DispenseReturn.objects.order_by("created_at").last()
        self.assertIsNotNone(ret.credit_note_id)
        self.assertIsNotNone(ret.refund_id)
        cn = CreditNote.objects.get(pk=ret.credit_note_id)
        ref = Refund.objects.get(pk=ret.refund_id)
        self.assertEqual(cn.invoice_id, issued.pk)
        self.assertEqual(ref.invoice_id, issued.pk)
        self.assertEqual(ref.amount, cn.total)
        api_ret = res.data["dispenses"][0]["lines"][0]["returns"][-1]
        self.assertEqual(api_ret["credit_note_number"], cn.number)
        self.assertEqual(Decimal(api_ret["refund_amount"]), ref.amount)
        self.assertEqual(self.balance(self.item), 105)
        self.assertEqual(Invoice.objects.get(pk=issued.pk).status, Invoice.Status.FINALISED)

    def test_repeated_request_returns_once(self):
        request_id = str(uuid.uuid4())
        for _ in range(2):
            self.assertEqual(self.give_back(self.row, "4", request_id=request_id).status_code, 201)
        self.assertEqual((DispenseReturn.objects.count(), self.balance(self.item)), (1, 104))
        self.assertEqual(self.give_back(self.row, "0").status_code, 400)

    def test_medicine_of_a_merged_record_can_still_be_returned(self):
        survivor = self.make_patient("Surviving Example Rai")
        self.sita.status, self.sita.merged_into = Patient.Status.MERGED, survivor
        self.sita.save()
        self.assertEqual(self.give_back(self.row, "4").status_code, 201)
        self.assertRefused(self.give_back(self.row, "1", dispense_again=True), "merged")

    def test_records_cannot_be_changed(self):
        with self.assertRaises(AppendOnlyError):
            self.row.save()
        with self.assertRaises(AppendOnlyError):
            DispenseLine.objects.all().delete()
        for table in ("dispense", "dispenseline"):
            with self.assertRaisesRegex(DatabaseError, "append-only"), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(f"DELETE FROM pharmacy_{table}")


class AccessTests(PharmacyBase):
    def setUp(self):
        super().setUp()
        self.rx = self.prescribe()
        self.dispense(self.rx)
        some = uuid.uuid4()
        rx, line = self.rx.pk, DispenseLine.objects.get().pk
        self.pharmacy = [
            ("get", "stores/", "read"), ("get", f"catalogue/?store_id={self.store.pk}", "read"), ("get", "expiry-alerts/", "read"),
            ("get", "safety-rules/", "read"), ("get", "prescriptions/", "write"), ("get", f"prescriptions/{rx}/", "write"),
            ("post", f"prescriptions/{rx}/check/", "write"), ("post", f"prescriptions/{rx}/dispense/", "write"),
            ("post", f"prescriptions/{rx}/close/", "write"), ("post", f"dispense-lines/{line}/returns/", "write"),
            ("get", "allergies/", "record_allergy"), ("post", "allergies/", "record_allergy"),
            ("post", f"allergies/{some}/retire/", "record_allergy"), ("post", "safety-rules/groups/", "configure_safety"),
            ("post", f"safety-rules/groups/{some}/retire/", "configure_safety"),
        ]
        self.narcotics = [("get", "balances/", "read"), ("get", "register/", "read"), ("post", "counts/", "write"), ("post", "adjustments/", "adjust")]
        self.endpoints = [(m, BASE + p, f"pharmacy.{a}") for m, p, a in self.pharmacy] + [
            (m, "/api/v1/narcotics/" + p, f"narcotics.{a}") for m, p, a in self.narcotics]

    def test_every_endpoint_needs_its_permission(self):
        role = Group.objects.create(name="Everything but one")
        client = self.api(self.staff("tester", role))
        everything = list(ModulePermission.objects.filter(module_id__in=("pharmacy", "narcotics", "registration")))
        for method, path, code in self.endpoints:
            RolePermission.objects.filter(group=role).delete()
            RolePermission.objects.bulk_create([RolePermission(group=role, permission=p) for p in everything if p.code != code])
            self.assertEqual(getattr(client, method)(path, {}, format="json").status_code, 403, (method, path, code))
            RolePermission.objects.filter(group=role).delete()
            RolePermission.objects.bulk_create([RolePermission(group=role, permission=p) for p in everything if p.code == code])
            self.assertNotEqual(getattr(client, method)(path, {}, format="json").status_code, 403, (method, path, code))
        self.assertEqual(APIClient().get(BASE + "stores/").status_code, 401)

    def test_default_roles(self):
        for role, patient_status, allergy_status in (("Doctor", 403, 200), ("Nurse", 403, 200), ("Insurance officer", 403, 403)):
            client = self.api(self.staff(f"role-{role[:3]}", role))
            self.assertEqual(client.get(BASE + "prescriptions/").status_code, patient_status, role)
            self.assertEqual(client.get(BASE + "allergies/", {"uhid": self.sita.uhid}).status_code, allergy_status, role)
            self.assertEqual(client.get(BASE + "expiry-alerts/").status_code, 200)

    def test_module_off(self):
        for module in ("pharmacy", "narcotics"):
            set_module_enabled(self.facility, module, False)
            for method, path, code in self.endpoints:
                if code.startswith(module):
                    self.assertEqual(getattr(self.client, method)(path, {}, format="json").status_code, 403, path)

    def test_another_facility_sees_nothing(self):
        branch = Facility.objects.create(code="B01", name="Branch", group_code="A01")
        ensure_facility_modules(branch)
        self.assertIsolated(branch, self.staff("branch-pharma", "Pharmacist", branch))

    def test_another_tenant_sees_nothing(self):
        tenant, facility = onboard_tenant(slug="rx-other", name="Other", plan_code="enterprise", facility_code="R01", facility_name="R")
        self.assertIsolated(facility, self.staff("tenant-pharma", "Pharmacist", facility))
        with tenant_context(tenant):
            self.assertEqual((Dispense.objects.count(), DispenseLine.objects.count(), PrescriptionFulfilment.objects.count()), (0, 0, 0))

    def assertIsolated(self, facility, user):
        client = self.api(user, facility)
        store = Store.objects.create(facility=facility, code="PHM", name="Branch pharmacy", kind="pharmacy")
        allergy = PatientAllergy.objects.create(facility=self.facility, patient=self.sita, substance="Demodol")
        line = DispenseLine.objects.get()
        self.assertEqual(client.get(BASE + "prescriptions/", {"state": "all"}).data, [])
        self.assertEqual(client.get(BASE + "prescriptions/", {"uhid": self.sita.uhid, "state": "all"}).data, [])
        self.assertEqual([row["name"] for row in client.get(BASE + "stores/").data], ["Branch pharmacy"])
        self.assertEqual(client.get(BASE + "catalogue/", {"store_id": str(store.pk)}).data, [])
        self.assertEqual(client.get(BASE + "expiry-alerts/").data, [])
        for path in (f"prescriptions/{self.rx.pk}/", f"catalogue/?store_id={self.store.pk}", f"allergies/?uhid={self.sita.uhid}"):
            self.assertEqual(client.get(BASE + path).status_code, 404, path)
        self.assertEqual(self.dispense(self.rx, client=client, store_id=str(store.pk)).status_code, 404)
        self.assertEqual(self.give_back(line, "1", client=client).status_code, 404)
        for path in (f"prescriptions/{self.rx.pk}/close/", f"allergies/{allergy.pk}/retire/"):
            self.assertEqual(client.post(BASE + path, {"reason": "x"}, format="json").status_code, 404, path)

    def test_database_policy_hides_other_tenants(self):
        other, _ = onboard_tenant(slug="rls-other", name="Other", plan_code="enterprise", facility_code="R02", facility_name="R")
        tables = [f"pharmacy_{name}" for name in ("dispense", "dispenseline", "safetyoverride", "dispensereturn", "controlleddrugregister",
                  "controlleddrugcount", "prescriptionfulfilment", "patientallergy", "substancegroup", "interactionrule", "paediatricdoserule")]
        with transaction.atomic(), connection.cursor() as cursor:
            cursor.execute("SELECT count(*) FROM pg_class WHERE relname = ANY(%s) AND relrowsecurity AND relforcerowsecurity", [tables])
            self.assertEqual(cursor.fetchone()[0], len(tables))
            cursor.execute(
                "DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'hms_rls_verify') "
                "THEN CREATE ROLE hms_rls_verify NOLOGIN NOSUPERUSER NOBYPASSRLS; END IF; END $$;")
            cursor.execute("GRANT USAGE ON SCHEMA public TO hms_rls_verify")
            cursor.execute("GRANT SELECT ON pharmacy_dispenseline TO hms_rls_verify")
            cursor.execute("SET LOCAL ROLE hms_rls_verify")
            for tenant, expected in ((self.facility.tenant_id, 1), (other.pk, 0)):
                cursor.execute("SELECT set_config('app.current_tenant_id', %s, true)", [str(tenant)])
                cursor.execute("SELECT count(*) FROM pharmacy_dispenseline")
                self.assertEqual(cursor.fetchone()[0], expected)
            cursor.execute("RESET ROLE")
            cursor.execute("SELECT set_config('app.current_tenant_id', '', true)")


class MergeBlockTests(PharmacyBase):
    def blockers(self):
        from apps.patients.merge_services import inspect_pair
        with transaction.atomic():
            _, summary = inspect_pair(self.sita, self.ram, self.facility)
        return [text for text in summary["blockers"] if "pharmacy" in text]

    def test_waiting_and_part_dispensed_prescriptions_block_a_merge(self):
        self.assertEqual(self.blockers(), [])
        rx = self.prescribe()
        self.assertEqual(len(self.blockers()), 1)
        set_module_enabled(self.facility, "pharmacy", False)
        self.assertEqual(self.blockers(), [])        # nobody here could close it
        set_module_enabled(self.facility, "pharmacy", True)
        self.dispense(rx)
        self.assertEqual(len(self.blockers()), 1)
        self.client.post(f"{BASE}prescriptions/{rx.pk}/close/", {"reason": "Rest bought outside"}, format="json")
        self.assertEqual(self.blockers(), [])

    def test_an_expired_prescription_does_not_block_a_merge(self):
        rx = self.prescribe()
        Prescription.objects.filter(pk=rx.pk).update(issued_at=timezone.now() - dt.timedelta(days=31))
        self.assertEqual(self.blockers(), [])
