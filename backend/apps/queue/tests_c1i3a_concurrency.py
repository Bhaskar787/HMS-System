"""Serialize walk-in issuance against scheduled booking for the same patient."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier

from django.db import close_old_connections, connections
from django.test import TransactionTestCase
from django.utils import timezone

from apps.queue import services as queue
from apps.queue.models import WalkInTicket
from apps.queue.tests import QueueTestBase
from apps.scheduling import services as scheduling
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.tests_helpers import admin_scope


class QueueBookingConcurrencyTests(TransactionTestCase):
    make_doctor = QueueTestBase.make_doctor
    make_patient = QueueTestBase.make_patient
    session = QueueTestBase.session
    at = staticmethod(QueueTestBase.at)

    def setUp(self):
        QueueTestBase.setUp(self)
        day = timezone.localdate() + timedelta(days=1)
        self.session(day, (11, 0), (13, 0))
        self.session(day, (14, 0), (15, 0), kind=DoctorSchedule.SessionType.APPOINTMENT)
        scheduling.generate_slots(day, day)
        self.slot = Slot.objects.filter(practitioner=self.doctor).first()
        self.booking_scope = admin_scope(self.facility.pk)

    def test_competing_booking_and_ticket_cannot_both_succeed(self):
        start = Barrier(2, timeout=20)

        def run(kind):
            close_old_connections()
            try:
                start.wait()
                if kind == "ticket":
                    queue.issue_ticket(self.sita.pk, self.doctor.pk, self.facility, scope=self.issue_scope)
                else:
                    scheduling.book(self.sita.pk, self.slot.pk, scope=self.booking_scope)
                return "success"
            except (queue.QueueError, scheduling.BookingError):
                return "conflict"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, ("ticket", "booking")))
        self.assertCountEqual(results, ["success", "conflict"])
        self.assertEqual(WalkInTicket.objects.filter(patient=self.sita).count()
                         + Appointment.objects.filter(patient=self.sita).count(), 1)
