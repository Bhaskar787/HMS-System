"""Real PostgreSQL races on beds, numbers and closing."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections, connections
from django.test import TransactionTestCase

from apps.emergency import services
from apps.emergency.models import BedStay, Disposition, EmergencyVisit
from apps.emergency.tests_base import EmergencyBase


class EmergencyConcurrencyTests(EmergencyBase, TransactionTestCase):
    def race(self, functions):
        barrier = Barrier(len(functions), timeout=20)

        def run(function):
            close_old_connections()
            try:
                barrier.wait()
                return function()
            except services.EmergencyError as problem:
                return problem
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return list(pool.map(run, functions))

    def winners(self, results):
        return [result for result in results if not isinstance(result, Exception)]

    def assign(self, visit, bed):
        return lambda: services.assign_bed(facility=self.facility, visit_id=visit.pk, bed_id=bed.pk, user=self.nurse)

    def test_one_bed_takes_one_patient(self):
        visits = [self.visit(self.patient(f"Racer {word}")) for word in ("One", "Two", "Three", "Four")]
        results = self.race([self.assign(visit, self.bed1) for visit in visits])
        self.assertEqual(len(self.winners(results)), 1)
        self.assertEqual(BedStay.objects.filter(bed=self.bed1, ended_at__isnull=True).count(), 1)

    def test_one_patient_takes_one_bed_and_opposite_moves_do_not_deadlock(self):
        first, second = self.visit(self.patient("Racer One")), self.visit(self.patient("Racer Two"))
        self.race([self.assign(first, self.bed1), self.assign(first, self.bed2)])
        self.assertEqual(BedStay.objects.filter(visit=first, ended_at__isnull=True).count(), 1)
        self.assign(first, self.bed1)()
        self.assign(second, self.bed2)()
        self.assertEqual(self.winners(self.race([self.assign(first, self.bed2), self.assign(second, self.bed1)])), [])
        self.assertEqual(BedStay.objects.filter(ended_at__isnull=True).count(), 2)

    def test_numbers_have_no_gap_when_known_and_unknown_patients_arrive_together(self):
        def unknown():
            return services.register_arrival(facility=self.facility, user=self.nurse, unknown={"sex": "M"}, complaint="x")

        patients = [self.patient(f"Racer {word}") for word in ("One", "Two", "Three")]
        known = [lambda patient=patient: self.visit(patient) for patient in patients]
        visits = self.winners(self.race([*known, unknown, unknown, unknown]))
        self.assertEqual(sorted(int(visit.encounter.number[-7:]) for visit in visits), [1, 2, 3, 4, 5, 6])

    def test_the_same_patient_is_registered_once(self):
        patient = self.patient()
        self.assertEqual(len(self.winners(self.race([lambda: self.visit(patient)] * 4))), 1)
        self.assertEqual(self.visit(self.patient("Next Example")).encounter.number[-7:], "0000002")

    def test_a_visit_closes_once(self):
        visit = self.visit()
        services.take_patient(facility=self.facility, visit_id=visit.pk, user=self.doctor)

        def close(kind, **data):
            return lambda: services.close_visit(
                facility=self.facility, visit_id=visit.pk, user=self.doctor, kind=kind, data={"summary": "x", **data})

        results = self.race([close("discharge"), close("refer", referred_to="Elsewhere"), close("discharge")])
        self.assertEqual((len(self.winners(results)), Disposition.objects.count()), (1, 1))

    def test_a_closing_visit_never_keeps_a_bed(self):
        visit = self.visit()
        services.take_patient(facility=self.facility, visit_id=visit.pk, user=self.doctor)
        self.race([self.assign(visit, self.bed1), lambda: services.close_visit(
            facility=self.facility, visit_id=visit.pk, user=self.doctor, kind="discharge", data={"summary": "x"})])
        self.assertEqual(EmergencyVisit.objects.get(pk=visit.pk).status, "closed")
        self.assertFalse(BedStay.objects.filter(ended_at__isnull=True).exists())

    def test_one_medico_legal_case_per_visit(self):
        visit = self.visit()

        def save():
            return services.save_case(facility=self.facility, visit_id=visit.pk, expected_version=0, user=self.doctor,
                                      fields={"incident_type": "fall", "description": "Fell"})

        self.assertEqual(len(self.winners(self.race([save, save, save]))), 1)
