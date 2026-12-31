"""Controlled drugs: two people, the register, counts and corrections."""
import uuid
from datetime import timedelta
from decimal import Decimal

from django.db import DatabaseError, connection, transaction

from apps.core.errors import AppendOnlyError
from apps.core.models import Department, Facility, SecurityAuditEvent
from apps.core.modules import ensure_facility_modules, set_module_enabled
from apps.identity.models import PractitionerProfile
from apps.stores.models import StockLedger, Store
from apps.stores.services import create_indent, issue_indent

from .models import ControlledDrugCount, ControlledDrugRegister, Dispense, DispenseLine
from .tests import PharmacyBase, rx_line

URL = "/api/v1/narcotics/"


class NarcoticsBase(PharmacyBase):
    def setUp(self):
        super().setUp()
        self.drug = self.make_item("CTL-1", "Controlex 10mg", "controlex", is_narcotic=True)
        self.batch = self.stock(self.drug, "C1", "50")

    def prescribe_controlled(self, **changes):
        return self.prescribe(rx_line("Controlex", **{"controlled": True, "strength": "10 mg", **changes}))

    def balances(self):
        return list(ControlledDrugRegister.objects.filter(item=self.drug, store=self.store).order_by("sequence")
                    .values_list("entry_type", "qty_delta", "balance_after"))


class ControlledDispenseTests(NarcoticsBase):
    def test_register_records_both_people_and_the_running_balance(self):
        rx = self.prescribe_controlled()
        line = self.line(rx, item=self.drug)
        self.assertTrue(self.check(rx, line).data["needs_witness"])
        response = self.dispense(rx, line, witness=self.signed())
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(self.balances(), [("grn", 50, 50), ("dispense", -5, 45)])
        row = ControlledDrugRegister.objects.get(entry_type="dispense")
        self.assertEqual((row.created_by, row.witness, row.patient, row.prescription, row.ledger_entry.movement_type),
                         (self.pharmacist, self.second, self.sita, rx, "dispense"))
        self.assertIn("NMC-Q-1", row.prescriber)

    def test_witness_must_sign_as_themselves_and_be_authorised(self):
        rx = self.prescribe_controlled()
        front = self.staff("desk", "Front office")
        for witness, text in ((None, "second authorised person"), ({"username": "pharma-2", "password": "wrong"}, "not correct"),
                              ({"username": "nobody", "password": "x"}, "not correct"), (self.signed(self.pharmacist), "different person"),
                              (self.signed(front), "not authorised to witness")):
            self.assertRefused(self.dispense(rx, self.line(rx, item=self.drug), witness=witness), text)
        self.assertEqual(self.dispense(rx, self.line(rx, item=self.drug), witness={"username": "pharma-2"}).status_code, 400)
        self.assertFalse(Dispense.objects.exists())
        self.assertEqual(SecurityAuditEvent.objects.filter(action="narcotics.witness.verified", result="failure").count(), 4)

    def test_a_nurse_or_doctor_from_any_department_here_may_witness(self):
        ward = Department.objects.create(facility=self.facility, code="WARD-W", name="Ward W")
        for role in ("Nurse", "Doctor"):
            person = self.staff(f"second-{role}", role, department=ward)
            rx = self.prescribe_controlled()
            response = self.dispense(rx, self.line(rx, item=self.drug, quantity="1"), witness=self.signed(person))
            self.assertEqual(response.status_code, 201, response.content)
            self.assertEqual(ControlledDrugRegister.objects.order_by("-sequence").first().witness, person)
            # Signing does not open the register, or let them dispense.
            self.assertEqual(self.api(person).get(URL + "balances/").status_code, 403)
        person = self.staff("former-nurse", "Nurse", valid_from=self.today - timedelta(days=9), valid_to=self.today - timedelta(days=1))
        self.assertRefused(self.dispense(rx, self.line(rx, item=self.drug, quantity="1"), witness=self.signed(person)), "not authorised to witness")

    def test_a_nurse_of_another_facility_may_not_witness(self):
        branch = Facility.objects.create(code="B09", name="Branch", group_code="A01")
        ensure_facility_modules(branch)
        rx = self.prescribe_controlled()
        away = self.staff("away-nurse", "Nurse", branch)
        self.assertRefused(self.dispense(rx, self.line(rx, item=self.drug), witness=self.signed(away)), "not authorised to witness")

    def test_a_sealed_pack_never_goes_over_for_a_controlled_drug(self):
        rx = self.prescribe_controlled(quantity=60)
        line = self.line(rx, item=self.drug, quantity="1", prescribed_units_each="100")
        self.assertRefused(self.dispense(rx, line, witness=self.signed()), "100 is more than the 60 left")

    def test_a_small_covers_number_cannot_release_more_than_prescribed(self):
        rx = self.prescribe_controlled(quantity=5)
        # 40 tablets, each said to cover a tenth of a prescribed tablet, would pass as "4 of 5".
        line = self.line(rx, item=self.drug, quantity="40", prescribed_units_each="0.1")
        self.assertRefused(self.check(rx, line), "at least 1")
        self.assertRefused(self.dispense(rx, line, witness=self.signed()), "at least 1")
        self.assertEqual(self.balances(), [("grn", 50, 50)])

    def test_password_guessing_is_limited(self):
        rx = self.prescribe_controlled()
        codes = [self.dispense(rx, self.line(rx, item=self.drug), witness={"username": "pharma-2", "password": f"guess{n}"}).status_code
                 for n in range(11)]
        self.assertEqual(codes[-1], 429)

    def test_flags_that_disagree_need_a_reason_and_a_witness(self):
        unflagged = self.prescribe_controlled(controlled=False)
        line = self.line(unflagged, item=self.drug)
        self.assertRefused(self.dispense(unflagged, line, witness=self.signed()), "the doctor marked it not controlled")
        flagged = self.prescribe(rx_line(controlled=True))
        self.assertRefused(self.dispense(flagged, witness=self.signed()), "the stock item is not controlled")
        why = {"controlled_mismatch_reason": "Confirmed with doctor by phone"}
        self.assertRefused(self.dispense(flagged, self.line(flagged, **why)), "second authorised person")
        self.assertEqual(self.dispense(flagged, self.line(flagged, **why), witness=self.signed()).status_code, 201)
        self.assertEqual(self.dispense(unflagged, {**line, **why}, witness=self.signed()).status_code, 201)
        self.assertEqual(DispenseLine.objects.filter(controlled_mismatch_reason=why["controlled_mismatch_reason"]).count(), 2)

    def test_prescriber_registration_is_checked_even_when_the_doctor_did_not_flag_it(self):
        rx = self.prescribe_controlled(controlled=False)
        line = self.line(rx, item=self.drug, controlled_mismatch_reason="Phone")
        PractitionerProfile.objects.filter(pk=self.doctor.pk).update(valid_until=self.today - timedelta(days=1))
        self.assertRefused(self.dispense(rx, line, witness=self.signed()), "registration had expired")

    def test_module_off_blocks_controlled_dispensing_but_the_register_still_records_stock(self):
        rx = self.prescribe_controlled()
        set_module_enabled(self.facility, "narcotics", False)
        self.assertRefused(self.dispense(rx, self.line(rx, item=self.drug), witness=self.signed()), "narcotics module is off")
        self.stock(self.drug, "C2", "5")
        self.assertEqual(self.balances()[-1], ("grn", 5, 55))

    def test_returns_go_through_the_register(self):
        rx = self.prescribe_controlled()
        self.dispense(rx, self.line(rx, item=self.drug), witness=self.signed())
        line = DispenseLine.objects.get()
        self.assertRefused(self.give_back(line, "1"), "second authorised person")
        self.assertEqual(self.give_back(line, "2", witness=self.signed()).status_code, 201)
        self.assertEqual(self.give_back(line, "3", resaleable=False, witness=self.signed()).status_code, 201)
        self.assertEqual(self.balances()[-2:], [("return_in", 2, 47), ("return_destroy", 0, 47)])
        self.assertEqual(ControlledDrugRegister.objects.get(entry_type="return_destroy").quantity, 3)


class RegisterTests(NarcoticsBase):
    def body(self, **extra):
        return {"store_id": str(self.store.pk), "item_id": str(self.drug.pk), "witness": self.signed(), **extra}

    def post(self, path, client=None, **extra):
        return (client or self.client).post(URL + path, self.body(**extra), format="json")

    def test_append_only_in_python_and_in_the_database(self):
        row = ControlledDrugRegister.objects.get()
        with self.assertRaises(AppendOnlyError):
            row.save()
        with self.assertRaises(AppendOnlyError):
            ControlledDrugRegister.objects.update(balance_after=1)
        for statement in ("UPDATE pharmacy_controlleddrugregister SET quantity = 1", "DELETE FROM pharmacy_controlleddrugregister"):
            with self.assertRaisesRegex(DatabaseError, "append-only"), transaction.atomic(), connection.cursor() as cursor:
                cursor.execute(statement)

    def test_transfer_between_stores_needs_a_second_person_and_writes_both_registers(self):
        ward = Store.objects.create(facility=self.facility, code="WRD", name="Ward", kind="ward")
        indent = create_indent(facility=self.facility, from_store=self.store, to_store=ward, lines=[{"item_id": self.drug.pk, "qty_requested": "20"}])
        type(indent).objects.filter(pk=indent.pk).update(created_by=self.pharmacist)
        with self.assertRaisesMessage(Exception, "someone other than the requester"):
            issue_indent(facility=self.facility, indent_id=indent.pk, actor=self.pharmacist)
        # Nobody on record as the requester: two people cannot be shown, so it is refused.
        type(indent).objects.filter(pk=indent.pk).update(created_by=None)
        with self.assertRaisesMessage(Exception, "someone other than the requester"):
            issue_indent(facility=self.facility, indent_id=indent.pk, actor=self.second)
        type(indent).objects.filter(pk=indent.pk).update(created_by=self.pharmacist)
        issue_indent(facility=self.facility, indent_id=indent.pk, actor=self.second)
        self.assertEqual(self.balances()[-1], ("transfer_out", -20, 30))
        self.assertEqual(ControlledDrugRegister.objects.get(store=ward).balance_after, 20)

    def test_daily_count(self):
        self.assertFalse(self.client.get(URL + "balances/").data[0]["counted_today"])
        self.assertEqual(self.post("counts/", counted_quantity="50").status_code, 201)
        row = self.client.get(URL + "balances/").data[0]
        self.assertEqual((row["balance"], row["counted_today"], row["last_count"]["difference"]), ("50.00", True, "0.00"))
        self.assertRefused(self.post("counts/", counted_quantity="48"), "register says 50.00")
        self.assertEqual(self.post("counts/", counted_quantity="48", note="Two missing, told in-charge").data["difference"], "-2.00")
        self.assertTrue(SecurityAuditEvent.objects.filter(action="narcotics.count.discrepancy").exists())
        self.assertEqual(self.balance(self.drug), 50)           # a count never moves stock
        self.assertRefused(self.post("counts/", counted_quantity="50", witness=self.signed(self.pharmacist)), "different person")
        self.assertEqual(ControlledDrugCount.objects.count(), 2)

    def test_correction_needs_the_adjust_permission_and_a_witness(self):
        change = {"batch_id": str(self.batch.pk), "qty_delta": "-2", "reason": "Investigated loss"}
        self.assertEqual(self.post("adjustments/", **change).status_code, 403)
        admin = self.api(self.staff("boss", "Hospital administrator"))
        self.assertEqual(self.post("adjustments/", admin, **change).status_code, 201)
        self.assertEqual(self.balances()[-1], ("adjustment", -2, 48))
        self.assertRefused(self.post("adjustments/", admin, **{**change, "qty_delta": "-49"}), "negative")
        self.assertRefused(self.post("adjustments/", admin, **{**change, "qty_delta": "0"}), "cannot be zero")
        stores = admin.post("/api/v1/stores/adjustments/", {**self.body(), **change}, format="json")
        self.assertRefused(stores, "narcotics register")
        self.assertEqual(self.balance(self.drug), 48)

    def test_register_view_hides_patients_the_reader_may_not_see(self):
        rx = self.prescribe_controlled()
        self.dispense(rx, self.line(rx, item=self.drug), witness=self.signed())
        query = {"store_id": str(self.store.pk), "item_id": str(self.drug.pk)}
        self.assertIn(self.sita.uhid, self.client.get(URL + "register/", query).data["entries"][0]["patient"])
        keeper = self.api(self.staff("keeper", "Storekeeper / purchase"))
        self.assertEqual(keeper.get(URL + "register/", query).data["entries"][0]["patient"], "Restricted")
        self.assertEqual(self.client.get(URL + "register/", {**query, "item_id": str(self.item.pk)}).status_code, 404)
        self.assertEqual(self.client.get(URL + "register/", {**query, "store_id": str(uuid.uuid4())}).status_code, 404)

    def test_other_facility_cannot_read_count_or_adjust(self):
        from apps.core.tenants import onboard_tenant
        _, other = onboard_tenant(slug="nar-other", name="O", plan_code="enterprise", facility_code="N01", facility_name="N")
        client = self.api(self.staff("other-pharma", "Pharmacist", other), other)
        self.assertEqual(client.get(URL + "balances/").data, [])
        self.assertEqual(client.get(URL + "register/", {"store_id": str(self.store.pk), "item_id": str(self.drug.pk)}).status_code, 404)
        self.assertEqual(self.post("counts/", client, counted_quantity="1").status_code, 404)

    def test_register_always_equals_the_ledger(self):
        total = sum(StockLedger.objects.filter(item=self.drug, store=self.store).values_list("qty_delta", flat=True), Decimal("0"))
        self.assertEqual(self.balances()[-1][2], total)
