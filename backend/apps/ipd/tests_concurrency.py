"""Real PostgreSQL races on beds, numbers, doses and leaving."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections, connections
from django.test import TransactionTestCase

from apps.charges.models import PendingCharge
from apps.core.errors import ModuleLockedError
from apps.core.modules import set_module_enabled
from apps.emergency.services import EmergencyError, cancel_admission_request
from apps.ipd import discharge, nursing, services
from apps.ipd.models import Admission, Bed, BedEvent, BedStay, Discharge, DoseRecord, GatePass
from apps.ipd.tests_base import IpdBase

REFUSALS = (services.IpdError, EmergencyError, ModuleLockedError)


class IpdConcurrencyTests(IpdBase, TransactionTestCase):
    def race(self, functions):
        """Run all at once. Anything but a readable refusal (a deadlock, say) fails the test."""
        barrier = Barrier(len(functions), timeout=20)

        def run(function):
            close_old_connections()
            try:
                barrier.wait()
                return function()
            except REFUSALS as problem:
                return problem
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return list(pool.map(run, functions))

    def winners(self, results):
        return [result for result in results if not isinstance(result, Exception)]

    def people(self, count):
        return [self.patient(f"Racer {word}") for word in ("One", "Two", "Three", "Four", "Five", "Six")[:count]]

    def move(self, admission, bed):
        return lambda: services.transfer(
            facility=self.facility, admission_id=admission.pk, bed_id=bed.pk, reason="x", user=self.nurse)

    def test_one_bed_takes_one_patient_and_numbers_have_no_gap(self):
        patients = self.people(4)
        results = self.race([lambda patient=patient: self.admit(patient) for patient in patients])
        self.assertEqual(len(self.winners(results)), 1)
        self.assertEqual(BedStay.objects.filter(bed=self.a, ended_at__isnull=True).count(), 1)
        left = [patient for patient in patients if not Admission.objects.filter(patient=patient).exists()]
        self.race([lambda: self.admit(left[0], self.b), lambda: self.admit(left[1], self.c)])
        self.assertEqual(sorted(int(row.encounter.number[-7:]) for row in Admission.objects.all()), [1, 2, 3])

    def test_one_patient_is_admitted_once(self):
        patient = self.patient()
        results = self.race([lambda bed=bed: self.admit(patient, bed) for bed in (self.a, self.b, self.c)])
        self.assertEqual(len(self.winners(results)), 1)
        self.assertEqual(Bed.objects.filter(status="occupied").count(), 1)

    def test_reserving_blocking_and_admitting_one_bed(self):
        first, second = self.people(2)
        scope = {"facility": self.facility, "bed_id": self.a.pk, "user": self.nurse}
        results = self.race([lambda: services.reserve_bed(patient=first, **scope), lambda: self.admit(second),
                             lambda: services.block_bed(reason="Broken", **scope)])
        self.assertEqual(len(self.winners(results)), 1)
        self.assertEqual(BedEvent.objects.filter(bed=self.a).count(), 1)

    def test_opposite_transfers_do_not_deadlock_or_lose_a_patient(self):
        one, two = (self.admit(patient, bed) for patient, bed in zip(self.people(2), (self.a, self.b)))
        self.assertEqual(self.winners(self.race([self.move(one, self.b), self.move(two, self.a)])), [])
        self.assertEqual(len(self.winners(self.race([self.move(one, self.c), self.move(two, self.c)]))), 1)
        self.assertEqual(BedStay.objects.filter(ended_at__isnull=True).count(), 2)
        self.assertEqual(Bed.objects.filter(status="occupied").count(), 2)

    def test_a_patient_leaves_once_and_frees_the_bed_they_are_on(self):
        admission = self.admit()
        self.race([lambda: self.leave(admission), lambda: self.leave(admission), self.move(admission, self.c)])
        self.assertEqual((Discharge.objects.count(), BedStay.objects.filter(ended_at__isnull=True).count()), (1, 0))
        self.assertFalse(Bed.objects.filter(status="occupied").exists())
        self.assertEqual(PendingCharge.objects.count(), 1)

    def test_a_dose_is_recorded_once(self):
        order = self.order(self.admit())

        def give(nurse):
            return lambda: nursing.record_dose(
                facility=self.facility, order_id=order.pk, outcome="given", user=nurse, seen_records=0)

        self.assertEqual(len(self.winners(self.race([give(self.nurse), give(self.nurse2), give(self.nurse)]))), 1)
        needed = self.order(Admission.objects.get(), schedule="as_needed", instructions="For pain")
        order = needed
        self.assertEqual(len(self.winners(self.race([give(self.nurse), give(self.nurse2)]))), 1)
        self.assertEqual(DoseRecord.objects.count(), 2)

    def test_stopping_an_order_and_leaving_do_not_deadlock_with_a_dose(self):
        admission = self.admit()
        order = self.order(admission)
        self.race([lambda: self.dose(order, seen_records=0), lambda: self.leave(admission),
                   lambda: nursing.stop_order(facility=self.facility, order_id=order.pk, reason="x", user=self.doctor)])
        order.refresh_from_db()
        self.assertEqual(order.status, "stopped")

    def test_one_handover_acknowledgement_one_clearance_and_one_gate_pass(self):
        row = nursing.write_handover(facility=self.facility, ward_id=self.med.pk, shift="Day", summary="x", user=self.nurse)
        third = self.staff("nurse3", "Nurse")
        self.assertEqual(len(self.winners(self.race([lambda user=user: nursing.acknowledge_handover(
            facility=self.facility, handover_id=row.pk, user=user) for user in (self.nurse2, third)]))), 1)
        people = [self.admit(patient, bed) for patient, bed in zip(self.people(2), (self.a, self.b))]
        for admission in people:
            self.leave(admission)
        first = {"facility": self.facility, "admission_id": people[0].pk}
        clear = lambda: discharge.approve_settlement(reason="Paid", user=self.cashier, **first)  # noqa: E731
        self.assertEqual(len(self.winners(self.race([clear, clear]))), 1)
        discharge.approve_settlement(facility=self.facility, admission_id=people[1].pk, reason="Paid", user=self.cashier)
        self.race([lambda admission=admission: discharge.issue_gate_pass(
            facility=self.facility, admission_id=admission.pk, released_to="self", user=self.desk) for admission in people * 2])
        self.assertEqual(sorted(row.number[-7:] for row in GatePass.objects.all()), ["0000001", "0000002"])

    def test_an_emergency_request_is_accepted_or_cancelled_not_both(self):
        row = self.er_request()
        results = self.race([
            lambda: self.admit(row.visit.patient, admission_request_id=row.pk),
            lambda: self.admit(row.visit.patient, self.b, admission_request_id=row.pk),
            lambda: cancel_admission_request(facility=self.facility, request_id=row.pk, reason="x", user=self.doctor)])
        self.assertEqual(len(self.winners(results)), 1)
        row.refresh_from_db()
        self.assertEqual(Admission.objects.count(), 1 if row.status == "accepted" else 0)

    def test_switching_the_module_off_races_with_an_admission(self):
        results = self.race([lambda: self.admit(), lambda: set_module_enabled(self.facility, "ipd", False)])
        self.assertEqual(len(self.winners(results)), 1)
