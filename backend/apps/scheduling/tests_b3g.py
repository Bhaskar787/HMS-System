from django.test import SimpleTestCase
from rest_framework.exceptions import ValidationError
from rest_framework.test import APIRequestFactory
from rest_framework.request import Request

from .pagination import AppointmentPagination


class PaginationValidationTests(SimpleTestCase):
    def test_default_and_maximum_page_size(self):
        factory = APIRequestFactory()
        paginator = AppointmentPagination()
        page = paginator.paginate_queryset(list(range(150)), Request(factory.get("/appointments/")))
        self.assertEqual(len(page), 20)
        paginator = AppointmentPagination()
        page = paginator.paginate_queryset(list(range(150)), Request(factory.get("/appointments/?page_size=999")))
        self.assertEqual(len(page), 100)

    def test_next_page_is_stable(self):
        paginator = AppointmentPagination()
        page = paginator.paginate_queryset(list(range(45)), Request(APIRequestFactory().get("/appointments/?page=2")))
        self.assertEqual(page, list(range(20, 40)))
        self.assertEqual(paginator.get_paginated_response(page).data["count"], 45)

    def test_invalid_values(self):
        for query in ("page=0", "page=-1", "page_size=abc", "page_size=0"):
            with self.subTest(query=query):
                request = Request(APIRequestFactory().get("/?" + query))
                with self.assertRaises(ValidationError):
                    AppointmentPagination().paginate_queryset([], request)

import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from django.db import close_old_connections
from django.test import TransactionTestCase
from rest_framework.exceptions import PermissionDenied

from . import tests as fixtures
from .booking_intents import BookingIntentConflict, book_with_key
from .models import Appointment, BookingRequest
from .tests_helpers import admin_scope


class BookingIntentTests(TransactionTestCase):
    setUp = fixtures.AppointmentApiTests.setUp
    make_patient = fixtures.AppointmentApiTests.make_patient

    def test_replay_conflict_and_current_scope(self):
        scope = admin_scope(self.facility.pk)
        data = {"patient_id": self.p1, "slot_id": self.slots[0].pk}
        key = str(uuid.uuid4())
        first = book_with_key(data, scope=scope, key=key)
        self.assertEqual(book_with_key(data, scope=scope, key=key).pk, first.pk)
        with self.assertRaises(BookingIntentConflict):
            book_with_key({**data, "slot_id": self.slots[1].pk}, scope=scope, key=key)
        from dataclasses import replace
        with self.assertRaises(PermissionDenied):
            book_with_key(data, scope=replace(scope, facility_id=-1), key=key)
        self.assertEqual(BookingRequest.objects.count(), 1)

    def test_concurrent_identical_requests(self):
        scope = admin_scope(self.facility.pk)
        key = str(uuid.uuid4())
        data = {"patient_id": self.p1, "slot_id": self.slots[0].pk}
        barrier = Barrier(2)

        def run():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return book_with_key(data, scope=scope, key=key).pk
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: run(), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertEqual(Appointment.objects.count(), 1)
        self.assertEqual(BookingRequest.objects.count(), 1)

    def test_failed_booking_leaves_no_key(self):
        scope = admin_scope(self.facility.pk)
        from .services import BookingError
        with self.assertRaises(BookingError):
            book_with_key({"patient_id": self.p1, "slot_id": -1}, scope=scope, key=str(uuid.uuid4()))
        self.assertFalse(BookingRequest.objects.exists())


class OperationalTests(TransactionTestCase):
    def test_cleanup_preserves_active_challenges_and_abuse_counters(self):
        from datetime import timedelta
        from django.core.management import call_command
        from django.utils import timezone
        from apps.portal.models import OTPAbuseBucket, OTPChallenge
        now = timezone.now()
        common = dict(purpose="login", contact_key="a" * 64, code_digest="b" * 64, created_at=now)
        old = OTPChallenge.objects.create(**common, expires_at=now - timedelta(days=31))
        live = OTPChallenge.objects.create(**common, expires_at=now + timedelta(minutes=5))
        bucket = OTPAbuseBucket.objects.create(key="c" * 64, window_start=now, count=4)
        call_command("hms_job", "cleanup")
        call_command("hms_job", "cleanup")
        self.assertFalse(OTPChallenge.objects.filter(pk=old.pk).exists())
        self.assertTrue(OTPChallenge.objects.filter(pk=live.pk).exists())
        bucket.refresh_from_db()
        self.assertEqual(bucket.count, 4)


class AppointmentAuditTests(TransactionTestCase):
    setUp = fixtures.AppointmentApiTests.setUp
    make_patient = fixtures.AppointmentApiTests.make_patient

    def test_replay_does_not_duplicate_audit_and_cancel_is_audited(self):
        from apps.core.models import SecurityAuditEvent
        from .services import cancel
        scope = admin_scope(self.facility.pk)
        data = {"patient_id": self.p1, "slot_id": self.slots[0].pk}
        key = str(uuid.uuid4())
        appointment = book_with_key(data, scope=scope, key=key)
        book_with_key(data, scope=scope, key=key)
        cancel(appointment.pk, "test", scope=scope)
        events = SecurityAuditEvent.objects.filter(resource_type="appointment", resource_id=str(appointment.pk))
        self.assertEqual(events.filter(action="appointment.booked").count(), 1)
        self.assertEqual(events.get(action="appointment.cancel").metadata["to"], "cancelled")
        self.assertNotIn(self.p1, str(list(events.values_list("metadata", flat=True))))
