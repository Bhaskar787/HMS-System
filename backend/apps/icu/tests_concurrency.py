"""Real PostgreSQL races on corrections and on marking a ward."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections, connections
from django.test import TransactionTestCase

from apps.core.errors import ModuleLockedError
from apps.icu import services
from apps.icu.models import FlowsheetEntry, IcuUnit
from apps.icu.tests import IcuBase


class IcuConcurrencyTests(IcuBase, TransactionTestCase):
    def race(self, *functions):
        """Run all at once. Anything but a readable refusal (a deadlock, say) fails the test."""
        barrier = Barrier(len(functions), timeout=20)

        def run(function):
            close_old_connections()
            try:
                barrier.wait()
                return function()
            except (services.IcuError, ModuleLockedError) as problem:
                return problem
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return [row for row in pool.map(run, functions) if not isinstance(row, Exception)]

    def test_two_nurses_charting_at_once_lose_nothing_and_a_correction_happens_once(self):
        admission = self.admit_icu()
        self.assertEqual(len(self.race(*[lambda: self.entry(admission)] * 3)), 3)
        first = FlowsheetEntry.objects.first()
        fix = lambda: self.entry(admission, corrects_id=first.pk, note="x")  # noqa: E731
        self.assertEqual(len(self.race(fix, fix, fix)), 1)

    def test_a_ward_is_marked_once(self):
        mark = lambda: services.add_unit(facility=self.facility, ward_id=self.med.pk, kind="icu", user=self.admin)  # noqa: E731
        self.assertEqual(len(self.race(mark, mark, mark)), 1)
        self.assertEqual(IcuUnit.objects.filter(ward=self.med).count(), 1)

    def test_charting_races_with_the_patient_leaving(self):
        admission = self.admit_icu()
        self.race(lambda: self.entry(admission), lambda: self.leave(admission), lambda: self.entry(admission))
        admission.refresh_from_db()
        self.assertEqual(admission.status, "discharged")
