"""PostgreSQL acceptance races for queue tokens and doctor transitions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import close_old_connections, connections
from django.test import TransactionTestCase
from django.utils import timezone

from apps.core.models import SecurityAuditEvent
from apps.queue import services
from apps.queue.models import WalkInTicket
from apps.queue.tests import QueueTestBase
from apps.queue.tests_helpers import doctor_scope


class QueueIntegrationConcurrencyTests(TransactionTestCase):
    make_doctor = QueueTestBase.make_doctor
    make_patient = QueueTestBase.make_patient
    session = QueueTestBase.session
    at = staticmethod(QueueTestBase.at)

    def setUp(self):
        QueueTestBase.setUp(self)
        self.day = timezone.localdate() + timedelta(days=1)
        self.session(self.day, (11, 0), (13, 0))
        self.now = self.at(self.day, 10)

    def parallel(self, *functions):
        barrier = Barrier(len(functions), timeout=20)

        def run(function):
            close_old_connections()
            try:
                barrier.wait()
                return function()
            except services.QueueError:
                return None
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return list(pool.map(run, functions))

    def issue(self, patient):
        return services.issue_ticket(patient.pk, self.doctor.pk, self.facility,
                                     scope=self.issue_scope, now=self.now).pk

    def test_parallel_issuance_allocates_unique_tokens(self):
        patients = [self.sita, self.ram] + [self.make_patient(f"Synthetic {i}") for i in range(4)]
        results = self.parallel(*(lambda p=p: self.issue(p) for p in patients))
        self.assertNotIn(None, results)
        self.assertEqual(sorted(WalkInTicket.objects.values_list("token_number", flat=True)), list(range(1, 7)))
        self.assertEqual(SecurityAuditEvent.objects.filter(action="walk_in.issued").count(), 6)

    def test_parallel_call_next_has_one_active_call(self):
        self.issue(self.sita)
        self.issue(self.ram)
        scope = doctor_scope(self.doctor.pk)
        def call():
            return services.call_next(self.doctor.pk, self.facility, self.now, scope=scope).pk
        results = self.parallel(call, call)
        self.assertEqual(sum(result is not None for result in results), 1)
        self.assertEqual(WalkInTicket.objects.filter(status="called").count(), 1)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="walk_in.called").count(), 1)

    def test_cancel_competes_with_reissue_without_duplicate_active_visit(self):
        ticket_id = self.issue(self.sita)
        self.parallel(lambda: services.cancel(ticket_id, "Synthetic", now=self.now).pk,
                      lambda: self.issue(self.sita))
        self.assertLessEqual(WalkInTicket.objects.filter(patient=self.sita, status__in=WalkInTicket.ACTIVE).count(), 1)
        self.assertEqual(WalkInTicket.objects.get(pk=ticket_id).status, "cancelled")
        self.assertEqual(SecurityAuditEvent.objects.filter(action="walk_in.cancelled").count(), 1)
