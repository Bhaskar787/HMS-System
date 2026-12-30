"""Visit integrity across scheduled and walk-in workflows."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.core.models import Department
from apps.queue import services as queue
from apps.queue.models import WalkInTicket
from apps.queue.tests import QueueTestBase
from apps.scheduling import services as scheduling
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.booking_intents import book_with_key
from apps.scheduling.scope import SchedulingScope
from apps.scheduling.selectors import visit_conflict
from apps.scheduling.tests_helpers import admin_scope


def setup_sessions(test):
    test.day = timezone.localdate() + timedelta(days=2)
    test.session(test.day, (11, 0), (13, 0))
    test.session(test.day, (14, 0), (15, 0), kind=DoctorSchedule.SessionType.APPOINTMENT)
    scheduling.generate_slots(test.day, test.day)
    test.slots = list(Slot.objects.filter(practitioner=test.doctor).order_by("start_at"))
    test.booking_scope = admin_scope(test.facility.pk)


class VisitIntegrityTests(QueueTestBase):
    def setUp(self):
        super().setUp()
        setup_sessions(self)

    def book(self, slot=None):
        return scheduling.book(self.sita.pk, (slot or self.slots[0]).pk, scope=self.booking_scope)

    def ticket(self, doctor=None):
        return queue.issue_ticket(self.sita.pk, (doctor or self.doctor).pk, self.facility,
                                  scope=self.issue_scope)

    def test_same_day_duplicate_appointments_and_walk_ins(self):
        self.book()
        with self.assertRaises(scheduling.BookingError):
            self.book(self.slots[1])
        with self.assertRaises(queue.QueueError):
            self.ticket()
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertFalse(WalkInTicket.objects.exists())

    def test_walk_in_blocks_booking_and_duplicate_ticket_until_cancelled(self):
        ticket = self.ticket()
        with self.assertRaises(queue.QueueError):
            self.ticket()
        with self.assertRaises(scheduling.BookingError):
            self.book()
        queue.cancel(ticket.pk, "Test cancellation")
        self.assertIsNone(visit_conflict(self.sita.pk, self.doctor.pk, self.day))
        self.book()

    def test_expired_hold_does_not_block_and_is_expired_before_rebooking(self):
        hold = Appointment.objects.create(patient=self.sita, slot=self.slots[0],
            practitioner=self.doctor, appointment_date=self.day, status=Appointment.Status.HELD,
            hold_expires_at=timezone.now() - timedelta(minutes=1))
        self.assertIsNone(visit_conflict(self.sita.pk, self.doctor.pk, self.day))
        self.book(self.slots[1])
        hold.refresh_from_db()
        self.assertEqual(hold.status, Appointment.Status.EXPIRED)

    def test_live_hold_blocks_both_workflows(self):
        Appointment.objects.create(patient=self.sita, slot=self.slots[0], practitioner=self.doctor,
            appointment_date=self.day, status=Appointment.Status.HELD,
            hold_expires_at=timezone.now() + timedelta(minutes=10))
        with self.assertRaises(scheduling.BookingError):
            self.book(self.slots[1])
        with self.assertRaises(queue.QueueError):
            self.ticket()

    def test_different_doctors_and_departments_remain_independent(self):
        self.book()
        other_department = Department.objects.create(facility=self.facility, code="SURG", name="Surgery")
        other = self.make_doctor("DOC-2", "Other doctor", "NMC-2", self.facility, other_department)
        DoctorSchedule.objects.create(facility=self.facility, department=other_department, practitioner=other,
            weekday=(self.day.weekday() + 1) % 7, start_time="11:00", end_time="13:00",
            slot_minutes=15, valid_from=timezone.localdate(), session_type="walk_in")
        self.ticket(other)
        self.assertEqual(WalkInTicket.objects.filter(patient=self.sita).count(), 1)

    def test_failed_reschedule_keeps_original(self):
        original = self.book()
        self.slots[1].is_blocked = True
        self.slots[1].save(update_fields=["is_blocked"])
        with self.assertRaises(scheduling.BookingError):
            scheduling.reschedule(original.pk, self.slots[1].pk, scope=self.booking_scope)
        original.refresh_from_db()
        self.assertEqual(original.status, Appointment.Status.BOOKED)
        self.assertEqual(Appointment.objects.count(), 1)


class ConcurrentVisitTests(TransactionTestCase):
    make_doctor = QueueTestBase.make_doctor
    make_patient = QueueTestBase.make_patient
    session = QueueTestBase.session
    at = staticmethod(QueueTestBase.at)

    def setUp(self):
        QueueTestBase.setUp(self)
        setup_sessions(self)

    def compete(self, operations):
        barrier = Barrier(len(operations), timeout=20)

        def run(operation):
            close_old_connections()
            try:
                barrier.wait()
                operation()
                return "success"
            except (scheduling.BookingError, queue.QueueError):
                return "conflict"
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(operations)) as pool:
            return list(pool.map(run, operations))

    def book(self, index):
        scheduling.book(self.sita.pk, self.slots[index].pk, scope=self.booking_scope)

    def ticket(self):
        queue.issue_ticket(self.sita.pk, self.doctor.pk, self.facility, scope=self.issue_scope)

    def test_competing_booking_and_ticket(self):
        self.assertCountEqual(self.compete([lambda: self.book(0), self.ticket]), ["success", "conflict"])
        self.assertEqual(Appointment.objects.count() + WalkInTicket.objects.count(), 1)

    def test_competing_bookings_and_ticket_numbers(self):
        self.assertCountEqual(self.compete([lambda: self.book(0), lambda: self.book(1)]),
                              ["success", "conflict"])
        self.assertEqual(Appointment.objects.count(), 1)

    def test_reschedule_competes_with_walk_in(self):
        self.book(0)
        original = Appointment.objects.get()
        def move():
            scheduling.reschedule(original.pk, self.slots[1].pk, scope=self.booking_scope)
        self.assertCountEqual(self.compete([move, self.ticket]), ["success", "conflict"])
        self.assertFalse(WalkInTicket.objects.exists())
        self.assertEqual(Appointment.objects.filter(status=Appointment.Status.BOOKED).count(), 1)

    def test_keyed_booking_and_ticket_with_same_staff_actor(self):
        actor = get_user_model().objects.get(pk=self.issue_scope.actor_id)
        scope = SchedulingScope(self.facility.pk, actor=actor, permission="appointments.write")
        key = uuid4()
        def keyed():
            book_with_key({"patient_id": self.sita.pk, "slot_id": self.slots[0].pk},
                          scope=scope, key=key)
        self.assertCountEqual(self.compete([keyed, self.ticket]), ["success", "conflict"])
        self.assertEqual(Appointment.objects.count() + WalkInTicket.objects.count(), 1)
