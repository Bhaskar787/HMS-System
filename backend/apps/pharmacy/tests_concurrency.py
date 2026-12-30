"""Real threads on PostgreSQL: several people at once on the same stock, line and register."""
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import Decimal
from threading import Barrier, Event

from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections, transaction
from django.test import TransactionTestCase
from django.utils import timezone

from apps.charges.models import PendingCharge
from apps.emr import services as emr
from apps.queue import services as queue
from apps.queue.tests import QueueTestBase
from apps.stores.models import StockLedger, Vendor
from apps.stores.services import available_batches, receive_grn

from . import services
from .models import ControlledDrugRegister, Dispense, DispenseLine
from .narcotics import lock_controlled_item
from .tests import PharmacyFixture, rx_line


class PharmacyConcurrencyTests(PharmacyFixture, TransactionTestCase):
    make_doctor = QueueTestBase.make_doctor
    make_patient = QueueTestBase.make_patient
    session = QueueTestBase.session
    at = staticmethod(QueueTestBase.at)

    def setUp(self):
        QueueTestBase.setUp(self)
        self.day = timezone.localdate() + timedelta(days=1)
        self.session(self.day, (11, 0), (13, 0))
        self.build_pharmacy()

    def issue(self, patient):
        return queue.issue_ticket(patient.pk, self.doctor.pk, self.facility, scope=self.issue_scope, now=self.at(self.day, 10))

    def race(self, functions):
        barrier = Barrier(len(functions), timeout=20)

        def run(fn):
            close_old_connections()
            try:
                barrier.wait()
                fn()
                return "ok"
            except (ValidationError, emr.EncounterError):
                return "refused"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return sorted(pool.map(run, functions))

    def job(self, rx, item, quantity, request_id=None, **extra):
        lines = [{"prescription_item_id": rx.items.get().pk, "item_id": item.pk, "quantity": Decimal(quantity), "prescribed_units_each": Decimal("1")}]
        return lambda: services.dispense(facility=self.facility, store=self.store, prescription_id=rx.pk, request_id=request_id or uuid.uuid4(),
                                         lines=lines, overrides=[], actor=self.pharmacist, **extra)

    def test_two_patients_cannot_take_the_same_last_tablets(self):
        item = self.make_item("LAST", "Lastol")
        self.stock(item, "L1", "4")
        self.stock(item, "L2", "4", days=200)
        jobs = [self.job(self.prescribe(rx_line("Lastol"), patient=patient), item, "5") for patient in (self.sita, self.ram)]
        self.assertEqual(self.race(jobs), ["ok", "refused"])
        self.assertEqual(self.balance(item), 3)
        self.assertEqual(sum(PendingCharge.objects.values_list("quantity", flat=True)), 5)

    def test_one_prescription_is_never_over_dispensed(self):
        rx = self.prescribe()                                     # 15 prescribed
        self.assertEqual(self.race([self.job(rx, self.item, "10")] * 3), ["ok", "refused", "refused"])
        self.assertEqual(self.balance(self.item), 100)

    def test_a_double_click_dispenses_once(self):
        rx, request_id = self.prescribe(), uuid.uuid4()
        self.assertEqual(self.race([self.job(rx, self.item, "5", request_id)] * 3), ["ok"] * 3)
        self.assertEqual(Dispense.objects.count(), 1)

    def test_doctor_cancelling_and_pharmacist_dispensing_cannot_both_win(self):
        rx = self.prescribe()
        cancel = lambda: emr.cancel_prescription(rx.pk, encounter_id=rx.encounter_id, practitioner_id=self.doctor.pk, reason="Wrong")
        self.assertEqual(self.race([self.job(rx, self.item, "5"), cancel]), ["ok", "refused"])
        rx.refresh_from_db()
        self.assertEqual(rx.status == "cancelled", not Dispense.objects.exists())

    def test_returns_never_exceed_what_was_dispensed(self):
        rx = self.prescribe()
        self.job(rx, self.item, "5")()
        line = DispenseLine.objects.get()
        jobs = [lambda: services.return_line(facility=self.facility, line_id=line.pk, request_id=uuid.uuid4(), quantity=Decimal("3"),
                                             is_resaleable=True, dispense_again=False, reason="Extra", actor=self.pharmacist)] * 3
        self.assertEqual(self.race(jobs), ["ok", "refused", "refused"])
        self.assertEqual(self.balance(self.item), 108)
        self.assertEqual(PendingCharge.objects.get(status="pending").quantity, 2)

    def test_register_stays_in_sequence_when_stock_arrives_during_dispensing(self):
        drug = self.make_item("CTL", "Controlex", is_narcotic=True)
        self.stock(drug, "C0", "100")
        jobs = [self.job(self.prescribe(rx_line("Controlex", controlled=True), patient=patient), drug, "5",
                         witness=self.second, can_handle_controlled=True) for patient in (self.sita, self.ram)]
        jobs += [lambda name=name: self.stock(drug, name, "10") for name in ("C1", "C2", "C3")]
        self.assertEqual(self.race(jobs), ["ok"] * 5)
        rows = list(ControlledDrugRegister.objects.filter(item=drug).order_by("sequence"))
        self.assertEqual([row.sequence for row in rows], list(range(1, 7)))
        for before, after in zip(rows, rows[1:]):
            self.assertEqual(before.balance_after, after.balance_before)
        self.assertEqual(rows[-1].balance_after, self.balance(drug))
        self.assertEqual(self.balance(drug), 120)

    def test_topping_up_a_batch_never_deadlocks_with_dispensing_it(self):
        """Dispensing holds the batch and wants the item; the delivery holds the item and refers to the batch."""
        drug = self.make_item("CTL", "Controlex", is_narcotic=True)
        batch = self.stock(drug, "C0", "100")
        vendor = Vendor.objects.create(tenant=self.facility.tenant, facility=self.facility, code="V1", name="Demo vendor")
        batch_held, item_held = Event(), Event()

        def dispensing():
            with transaction.atomic():
                available_batches(facility=self.facility, store=self.store, item=drug, lock=True)
                batch_held.set()
                self.assertTrue(item_held.wait(20))
                lock_controlled_item(self.facility, drug.pk)

        def delivery():
            self.assertTrue(batch_held.wait(20))
            with transaction.atomic():
                receive_grn(facility=self.facility, store=self.store, vendor=vendor, actor=None, lines=[{
                    "item_id": drug.pk, "batch_no": "C0", "expiry_date": batch.expiry_date, "qty_received": "1", "unit_cost": "1",
                    "mrp": batch.mrp * drug.conversion_factor}])
                item_held.set()

        self.assertEqual(self.race([dispensing, delivery]), ["ok", "ok"])
        self.assertEqual(StockLedger.objects.filter(batch=batch).count(), 2)
        self.assertEqual(ControlledDrugRegister.objects.filter(item=drug).count(), 2)
