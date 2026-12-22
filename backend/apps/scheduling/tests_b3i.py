"""API lifecycle audit and approved Kathmandu arrival policy regressions."""
import datetime as dt
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone

from apps.core.models import SecurityAuditEvent
from . import services, tests as fixtures
from .models import Appointment, BookingRequest
from .tests_helpers import admin_scope

NEPAL = ZoneInfo("Asia/Kathmandu")


class BookingExpiryTests(TestCase):
    setUp = fixtures.AppointmentApiTests.setUp
    make_patient = fixtures.AppointmentApiTests.make_patient

    def test_expired_key_cannot_replay_or_create_another_booking(self):
        from .booking_intents import BookingIntentConflict, book_with_key
        scope = admin_scope(self.facility.pk)
        data = {"patient_id": self.p1, "slot_id": self.slots[0].pk}
        key = str(uuid.uuid4())
        book_with_key(data, scope=scope, key=key)
        BookingRequest.objects.update(expires_at=timezone.now() - dt.timedelta(seconds=1))
        with self.assertRaises(BookingIntentConflict):
            book_with_key(data, scope=scope, key=key)
        self.assertEqual(Appointment.objects.count(), 1)


class LifecycleApiTests(TestCase):
    setUp = fixtures.AppointmentApiTests.setUp
    make_patient = fixtures.AppointmentApiTests.make_patient
    url = fixtures.AppointmentApiTests.url
    book = fixtures.AppointmentApiTests.book
    check_in_at_slot = fixtures.AppointmentApiTests.check_in_at_slot
    reschedule = fixtures.AppointmentApiTests.reschedule

    def events(self, pk, action):
        return SecurityAuditEvent.objects.filter(resource_type="appointment", resource_id=str(pk),
                                                action="appointment." + action, result="success")

    def test_lifecycle_has_one_event_per_transition(self):
        appointment = self.book(self.p1, self.slots[0]).json()
        pk = appointment["id"]
        self.assertEqual(self.events(pk, "booked").count(), 1)
        self.assertEqual(self.check_in_at_slot(pk).status_code, 200)
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.client.post(self.url(pk, "start-consultation")).status_code, 200)
        self.assertEqual(self.client.post(self.url(pk, "complete")).status_code, 200)
        for action, before, after in [("check_in", "booked", "checked_in"),
                ("consultation_started", "checked_in", "in_consultation"),
                ("complete", "in_consultation", "completed")]:
            event = self.events(pk, action).get()
            self.assertEqual((event.metadata["from"], event.metadata["to"]), (before, after))
            self.assertEqual(event.metadata["department_id"], self.slots[0].department_id)
            self.assertIsNotNone(event.actor_id)
            self.assertIsNotNone(event.remote_addr)

    def test_reschedule_and_cancel_are_single_linked_events(self):
        pk = self.book(self.p1, self.slots[0]).json()["id"]
        moved = self.reschedule(pk, self.slots[1])
        self.assertEqual(moved.status_code, 200)
        replacement = moved.json()["id"]
        event = self.events(pk, "rescheduled").get()
        self.assertEqual(event.metadata["replacement_appointment_id"], str(replacement))
        self.assertEqual(Appointment.objects.get(pk=replacement).rescheduled_from_id, pk)
        response = self.client.post(self.url(replacement, "cancel"), {"reason": "Synthetic"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.events(replacement, "cancel").count(), 1)

    def test_manual_no_show_has_one_event(self):
        pk = self.book(self.p1, self.slots[0]).json()["id"]
        appt = Appointment.objects.get(pk=pk)
        deadline = appt.session_ends_at + dt.timedelta(minutes=30)
        with patch("apps.scheduling.services.timezone.now", return_value=deadline):
            self.assertEqual(self.client.post(self.url(pk, "no-show")).status_code, 200)
        self.assertEqual(self.events(pk, "no_show").count(), 1)

    def test_arrival_boundaries_use_kathmandu_date_and_snapshot(self):
        pk = self.book(self.p1, self.slots[0]).json()["id"]
        appt = Appointment.objects.get(pk=pk)
        midnight = dt.datetime.combine(appt.appointment_date, dt.time(), NEPAL)
        deadline = appt.session_ends_at + dt.timedelta(minutes=30)
        for instant in (midnight - dt.timedelta(microseconds=1), deadline + dt.timedelta(microseconds=1),
                        midnight + dt.timedelta(days=1)):
            with self.subTest(instant=instant), patch("apps.scheduling.services.timezone.now", return_value=instant):
                self.assertEqual(self.client.post(self.url(pk, "check-in")).status_code, 409)
        with patch("apps.scheduling.services.timezone.now", return_value=deadline):
            self.assertEqual(self.client.post(self.url(pk, "check-in")).status_code, 200)
        self.assertEqual(self.events(pk, "check_in").count(), 1)

    def test_early_same_day_including_utc_previous_day(self):
        pk = self.book(self.p1, self.slots[0]).json()["id"]
        appt = Appointment.objects.get(pk=pk)
        midnight = dt.datetime.combine(appt.appointment_date, dt.time(), NEPAL)
        with patch("apps.scheduling.services.timezone.now", return_value=midnight.astimezone(dt.timezone.utc)):
            self.assertEqual(self.client.post(self.url(pk, "check-in")).status_code, 200)


class ConcurrentCheckInTests(TransactionTestCase):
    setUp = fixtures.AppointmentApiTests.setUp
    make_patient = fixtures.AppointmentApiTests.make_patient

    def test_only_one_check_in_wins(self):
        scope = admin_scope(self.facility.pk)
        appt = services.book(self.p1, self.slots[0].pk, scope=scope)
        barrier = Barrier(2)
        instant = appt.slot.start_at

        def run():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                try:
                    services.check_in(appt.pk, scope=scope)
                    return True
                except services.BookingError:
                    return False
            finally:
                close_old_connections()

        with patch("apps.scheduling.services.timezone.now", return_value=instant):
            with ThreadPoolExecutor(max_workers=2) as executor:
                self.assertEqual(sorted(executor.map(lambda _: run(), range(2))), [False, True])
        self.assertEqual(SecurityAuditEvent.objects.filter(action="appointment.check_in",
                         resource_id=str(appt.pk), result="success").count(), 1)
