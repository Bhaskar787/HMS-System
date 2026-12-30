"""PostgreSQL encounter creation and module-disable serialization."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import close_old_connections, connections
from django.test import TransactionTestCase
from django.utils import timezone

from apps.core.errors import ModuleLockedError
from apps.core.modules import is_module_enabled, set_module_enabled
from apps.emr import services
from apps.emr.models import Encounter
from apps.queue import services as queue
from apps.queue.tests import QueueTestBase


class EncounterConcurrencyTests(TransactionTestCase):
    make_doctor = QueueTestBase.make_doctor
    make_patient = QueueTestBase.make_patient
    session = QueueTestBase.session
    at = staticmethod(QueueTestBase.at)

    def setUp(self):
        QueueTestBase.setUp(self)
        self.day = timezone.localdate() + timedelta(days=1)
        self.session(self.day, (11, 0), (13, 0))
        ticket = queue.issue_ticket(self.sita.pk, self.doctor.pk, self.facility,
                                    scope=self.issue_scope, now=self.at(self.day - timedelta(days=1), 10))
        self.visit = services.Visit(self.facility.pk, self.opd.pk, self.sita.pk,
                                    self.doctor.pk, walk_in_ticket_id=ticket.pk)

    def race(self, functions):
        barrier = Barrier(len(functions), timeout=20)

        def run(fn):
            close_old_connections()
            try:
                barrier.wait()
                return fn()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return list(pool.map(run, functions))

    def test_concurrent_open_returns_one_encounter(self):
        def open_visit():
            return services.open_encounter(self.visit).pk

        ids = self.race([open_visit] * 4)
        self.assertEqual(len(set(ids)), 1)
        self.assertEqual(Encounter.objects.filter(walk_in_ticket_id=self.visit.walk_in_ticket_id).count(), 1)

    def test_module_disable_and_open_cannot_both_win(self):
        def open_visit():
            return services.open_encounter(self.visit) is not None

        def disable():
            try:
                set_module_enabled(self.facility, "emr", False)
                return True
            except ModuleLockedError:
                return False

        opened, disabled = self.race([open_visit, disable])
        self.assertNotEqual(opened, disabled)
        self.assertEqual(is_module_enabled(self.facility, "emr"), opened)
        self.assertEqual(Encounter.objects.filter(facility=self.facility, status__in=Encounter.ACTIVE).exists(), opened)
