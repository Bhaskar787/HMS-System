"""Charges from OPD visits and laboratory orders, and returns of billed medicines."""
import datetime as dt
from decimal import Decimal
from uuid import uuid4

from django.test import TestCase, override_settings

from apps.billing import invoices, pricing, selectors
from apps.charges.models import PendingCharge
from apps.charges.services import mark_billed
from apps.emr import services as emr
from apps.emr.selectors import encounter_for_walk_in_ticket
from apps.emr.tests import WalkInEncounterBase
from apps.identity.models import RolePermission
from apps.laboratory.tests_orders import ORDER_SETTINGS, OrderFixtures
from apps.pharmacy.models import DispenseLine, DispenseReturn
from apps.pharmacy.tests import PharmacyBase
from apps.queue import services as queue
from apps.scheduling.models import Appointment, DoctorSchedule, Slot

D = Decimal


class ConsultationTests(WalkInEncounterBase):
    def book(self, patient, channel, minute):
        day = self.day + dt.timedelta(days=1)
        schedule = DoctorSchedule.objects.filter(session_type="appointment").first() or self.session(day, (11, 0), (12, 0), "appointment")
        slot = Slot.objects.create(schedule=schedule, facility=self.facility, department=self.opd, practitioner=self.doctor,
                                   start_at=self.at(day, 11, minute), end_at=self.at(day, 11, minute + 10))
        return Appointment.objects.create(patient=patient, slot=slot, practitioner=self.doctor, appointment_date=day,
                                          channel=channel, status="booked", session_ends_at=self.at(day, 12))

    def test_a_walk_in_paid_at_the_desk_is_not_charged_again(self):
        self.issue(self.sita)
        self.assertFalse(PendingCharge.objects.exists())

    @override_settings(WALK_IN_FEE_NPR="0")
    def test_a_walk_in_without_a_desk_fee_is_charged_once_and_released_when_cancelled(self):
        ticket = self.issue(self.sita)
        charge = PendingCharge.objects.get()
        self.assertEqual((charge.service_code, charge.unit_price, charge.source_id),
                         (f"OPD-CONSULT-{self.opd.code}", None, str(encounter_for_walk_in_ticket(ticket.pk).pk)))
        queue.cancel(ticket.pk, "Left", now=self.at(self.day, 10, 20))
        charge.refresh_from_db()
        self.assertEqual(charge.status, "cancelled")

    @override_settings(WALK_IN_FEE_NPR="0")
    def test_a_billed_visit_can_still_become_a_no_show(self):
        self.issue(self.sita)
        charge = mark_billed(facility=self.facility, charge_id=PendingCharge.objects.get().pk, reference="INV-1")
        queue.mark_walk_in_no_shows(now=self.at(self.day + dt.timedelta(days=1), 0, 30))
        charge.refresh_from_db()
        self.assertEqual((charge.status, charge.source_cancel_reason), ("billed", "Walk-in no-show"))

    def test_an_appointment_is_charged_at_arrival_unless_paid_in_the_portal(self):
        from apps.scheduling.services import _emr
        for patient, channel, minute, charges in ((self.sita, "online", 0, 0), (self.ram, "counter", 10, 1)):
            appointment = self.book(patient, channel, minute)
            for _ in range(2):
                _emr(emr.open_encounter, appointment)
            self.assertEqual(PendingCharge.objects.count(), charges, channel)


@override_settings(**ORDER_SETTINGS)
class LabChargeTests(OrderFixtures, TestCase):
    def setUp(self):
        self.setup_lab()

    def lines(self):
        return list(PendingCharge.objects.order_by("service_code").values_list("service_code", "status", "unit_price"))

    def test_one_charge_per_test_or_panel_and_none_after_cancellation(self):
        panel = self.make_test("SYNTH-P", members=[{"member_version_id": self.test["id"], "position": 1, "required": True}])
        body, key = self.payload(versions=[self.test, panel]), uuid4()
        order = self.submit(body, key=key)
        self.submit(body, key=key, expected=200)
        self.assertEqual(self.lines(), [("LAB-SYNTH-A", "pending", None), ("LAB-SYNTH-P", "pending", None)])
        first = PendingCharge.objects.first()
        mark_billed(facility=self.facility, charge_id=first.pk, reference="INV-1")
        self.order_action(order, "request-cancellation", self.doctor, "CLINIC", {"expected_revision": 1, "reason": "entered_in_error"})
        self.order_action(order, "cancel", self.technologist, "LAB", {"expected_revision": 2})
        self.assertEqual(sorted(PendingCharge.objects.values_list("status", flat=True)), ["billed", "cancelled"])
        first.refresh_from_db()
        self.assertIsNotNone(first.source_cancelled_at)


class BilledReturnTests(PharmacyBase):
    def setUp(self):
        super().setUp()
        self.boss = self.staff("boss", "Hospital administrator")
        pricing.save_settings(facility=self.facility, user=self.boss, legal_name="Synthetic", address="x", tax_number="0", medicine_tax_id=None,
                              discount_limit_percent=D("10"), refund_limit=D("0"), low_deposit_level=None)
        self.rx = self.prescribe()
        self.dispense(self.rx, self.line(self.rx, quantity="10"))
        self.row = DispenseLine.objects.get()
        self.bill = self.finalise()

    def finalise(self):
        invoice = invoices.create_draft(facility=self.facility, patient_id=self.sita.pk, user=self.pharmacist)
        return invoices.finalise(facility=self.facility, invoice_id=invoice.pk, version=invoice.version, user=self.pharmacist)

    def balance_of(self, invoice):
        return selectors.balances(invoice)["balance"]

    def test_each_return_credits_the_bill(self):
        self.assertEqual(self.bill.total, D("25"))
        self.assertEqual(self.give_back(self.row, "4").status_code, 201)
        self.assertEqual(self.balance_of(self.bill), D("15"))
        self.assertEqual(self.give_back(self.row, "6").status_code, 201)
        self.assertEqual((self.balance_of(self.bill), self.balance(self.item)), (0, 110))
        self.assertEqual(self.bill.credit_notes.count(), 2)
        self.assertRefused(self.give_back(self.row, "1"), "0 left")

    def test_a_repeated_return_credits_once(self):
        key = str(uuid4())
        for _ in range(2):
            self.give_back(self.row, "4", request_id=key)
        self.assertEqual((DispenseReturn.objects.count(), self.balance_of(self.bill)), (1, D("15")))

    def test_pharmacist_without_billing_permission_auto_credits_when_billing_enabled(self):
        from apps.core.modules import set_module_enabled

        RolePermission.objects.filter(permission__code="billing.write").delete()
        res = self.give_back(self.row, "1")
        self.assertEqual(res.status_code, 201, res.content)
        self.assertEqual(self.balance(self.item), 101)
        self.assertEqual(self.bill.credit_notes.count(), 1)

        # If billing module is switched off while a billed charge exists, return refuses safely.
        set_module_enabled(self.facility, "billing", False)
        self.assertRefused(self.give_back(self.row, "1"), "Billing must refund it")
        self.assertEqual(self.balance(self.item), 101)

    def test_a_return_after_the_bill_was_replaced_reaches_the_new_charge(self):
        invoices.issue_credit_note(facility=self.facility, invoice_id=self.bill.pk, reason="Wrong payer", user=self.boss, bill_again=True)
        self.assertEqual(self.give_back(self.row, "4").status_code, 201)
        self.assertEqual(PendingCharge.objects.get(status="pending").quantity, D("6"))
        again = self.finalise()
        self.assertEqual(again.total, D("15"))
        self.give_back(self.row, "6")
        self.assertEqual((self.balance_of(self.bill), self.balance_of(again)), (0, 0))
