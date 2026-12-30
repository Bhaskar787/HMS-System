"""Real PostgreSQL races on theatres, doctors, numbers and the steps of one operation."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections, connections
from django.test import TransactionTestCase

from apps.charges.models import PendingCharge
from apps.core.errors import ModuleLockedError
from apps.core.modules import set_module_enabled
from apps.ot import services
from apps.ot.models import ChecklistRecord, Implant, Operation, OperationReturn
from apps.ot.tests_base import NOTE, OtBase


class OtConcurrencyTests(OtBase, TransactionTestCase):
    def race(self, *functions):
        """Run all at once. Anything but a readable refusal (a deadlock, say) fails the test."""
        barrier = Barrier(len(functions), timeout=20)

        def run(function):
            close_old_connections()
            try:
                barrier.wait()
                return function()
            except (services.OtError, ModuleLockedError) as problem:
                return problem
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return [row for row in pool.map(run, functions) if not isinstance(row, Exception)]

    def people(self, count):
        return [self.patient(f"Racer {word}") for word in ("One", "Two", "Three", "Four")[:count]]

    def test_one_theatre_slot_takes_one_operation(self):
        winners = self.race(*[lambda patient=patient: self.book(patient) for patient in self.people(4)])
        self.assertEqual((len(winners), Operation.objects.count()), (1, 1))

    def test_one_doctor_is_not_in_two_theatres_in_any_role(self):
        one, two, three = self.people(3)
        winners = self.race(
            lambda: self.book(one, surgeon=self.third_profile, anaesthetist=self.other_profile),
            lambda: self.book(two, theatre_id=self.t2.pk, surgeon=self.other_profile, anaesthetist=self.doctor_profile),
            lambda: self.book(three, theatre_id=self.t2.pk, surgeon=self.doctor_profile, anaesthetist=self.other_profile))
        self.assertEqual(len(winners), 1)

    def test_free_slots_are_all_booked_and_numbers_have_no_gap(self):
        self.race(*[lambda patient=patient, start=start: self.book(patient, start=start, end=start + 1)
                    for start, patient in enumerate(self.people(4))])
        self.assertEqual(sorted(int(row.number[-7:]) for row in Operation.objects.all()), [1, 2, 3, 4])

    def test_two_operations_moved_to_the_same_time(self):
        one, two = (self.book(patient, start=start, end=start + 1) for patient, start in zip(self.people(2), (0, 1)))
        winners = self.race(*[lambda row=row: self.change(row, starts_at=self.at(5), ends_at=self.at(6)) for row in (one, two)])
        self.assertEqual(len(winners), 1)

    def test_one_patient_enters_a_theatre(self):
        rows = [self.book(patient, start=start, end=start + 1) for patient, start in zip(self.people(2), (0, 1))]
        for row in rows:
            self.consent(row)
            self.confirm(row, "pre_op")
        self.assertEqual(len(self.race(*[lambda row=row: self.confirm(row, "sign_in") for row in rows])), 1)
        self.assertEqual(Operation.objects.filter(status="signed_in").count(), 1)

    def test_each_step_happens_once(self):
        operation = self.bring_to(self.book(), "sign_in")
        self.assertEqual(len(self.race(*[lambda: self.confirm(operation, "time_out")] * 3)), 1)
        self.assertEqual(ChecklistRecord.objects.filter(stage="time_out").count(), 1)
        self.confirm(operation, "sign_out")
        self.assertEqual(len(self.race(*[lambda: services.leave_theatre(**self.one(operation))] * 3)), 1)
        self.assertEqual(PendingCharge.objects.count(), 2)
        self.assertEqual(len(self.race(*[lambda: self.finish(operation)] * 3)), 1)
        self.assertEqual(OperationReturn.objects.count(), 1)
        save = lambda: services.save_note(**self.one(operation, self.doctor), expected_version=0, fields=NOTE)  # noqa: E731
        self.assertEqual(len(self.race(save, save)), 1)

    def test_cancelling_races_with_time_out(self):
        operation = self.bring_to(self.book(), "sign_in")
        winners = self.race(lambda: services.cancel(**self.one(operation), reason="x"), lambda: self.confirm(operation, "time_out"))
        self.assertEqual(len(winners), 1)

    def test_one_serial_number_is_implanted_once(self):
        one, two = self.people(2)
        rows = [self.bring_to(self.book(one), "time_out"), self.bring_to(self.book(
            two, theatre_id=self.t2.pk, surgeon=self.third_profile, anaesthesia="local", anaesthetist=None), "time_out")]
        self.assertEqual(len(self.race(*[lambda row=row: self.implant(row, serial_no="S-1") for row in rows])), 1)
        self.assertEqual(Implant.objects.count(), 1)

    def test_switching_the_module_off_races_with_a_booking(self):
        self.assertEqual(len(self.race(self.book, lambda: set_module_enabled(self.facility, "ot", False))), 1)
