"""Queue lifecycle dependencies and current doctor authority."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta
from threading import Barrier

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.identity.models import RoleAssignment, StaffProfile
from apps.identity.tests_b3n2 import Fixture, PASSWORD
from apps.patients import merge_services
from apps.patients.services import register_patient
from apps.queue import services as queue
from apps.queue.authorization import QueueScope
from apps.queue.models import WalkInTicket
from apps.scheduling.models import DoctorSchedule
from apps.scheduling.services import weekday_of


class QueueLifecycleFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate() + timedelta(days=2)
        self.schedule = DoctorSchedule.objects.create(facility=self.facility, department=self.dept,
            practitioner=self.practitioner, weekday=weekday_of(self.day), start_time=time(11),
            end_time=time(13), slot_minutes=15, valid_from=timezone.localdate(), session_type="walk_in")
        self.desk = self.staff("desk", "Front office")
        self.issue_scope = QueueScope(self.desk.pk, self.facility.pk, None, "queue.write")
        self.source = self.patient()

    def issue(self):
        return queue.issue_ticket(self.source.pk, self.practitioner.pk, self.facility, scope=self.issue_scope)

    def schedule_preview(self):
        self.client.force_authenticate(self.admin)
        return self.client.get(f"/api/v1/scheduling/schedules/{self.schedule.pk}/lifecycle/deactivate/")


class QueueLifecycleTests(QueueLifecycleFixture, TestCase):
    def test_all_unresolved_states_block_and_historical_does_not(self):
        ticket = self.issue()
        for status in WalkInTicket.ACTIVE:
            WalkInTicket.objects.filter(pk=ticket.pk).update(status=status)
            preview = self.schedule_preview()
            self.assertEqual(preview.status_code, 200, preview.data)
            self.assertIsNone(preview.data["confirmation"])
            self.assertIn("Unresolved walk-in tickets: 1", preview.data["dependencies"])
        WalkInTicket.objects.filter(pk=ticket.pk).update(status=WalkInTicket.Status.COMPLETED)
        preview = self.schedule_preview()
        self.assertTrue(preview.data["confirmation"])
        result = self.client.post(f"/api/v1/scheduling/schedules/{self.schedule.pk}/lifecycle/deactivate/",
            {"confirmation": preview.data["confirmation"], "reason": "availability_change", "confirmed": True},
            format="json")
        self.assertEqual(result.status_code, 200, result.data)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, WalkInTicket.Status.COMPLETED)

    def test_stale_confirmation_and_organizational_dependencies(self):
        preview = self.schedule_preview().data
        ticket = self.issue()
        result = self.client.post(f"/api/v1/scheduling/schedules/{self.schedule.pk}/lifecycle/deactivate/",
            {"confirmation": preview["confirmation"], "reason": "availability_change", "confirmed": True}, format="json")
        self.assertEqual(result.status_code, 409, result.data)
        self.client.force_authenticate(self.root)
        for kind, identifier in (("facility", self.facility.pk), ("department", self.dept.pk)):
            response = self.preview(kind, identifier, "deactivate")
            self.assertEqual(response.status_code, 200, response.data)
            self.assertIn("Unresolved walk in tickets: 1", response.data["dependencies"])
            self.assertIsNone(response.data["confirmation"])

    def test_security_suspension_allowed_but_departure_blocked(self):
        self.issue()
        self.client.force_authenticate(self.admin)
        depart = self.preview("staff", self.profile.staff_code, "depart")
        self.assertIsNone(depart.data["confirmation"])
        suspend = self.preview("staff", self.profile.staff_code, "suspend")
        self.assertTrue(suspend.data["confirmation"], suspend.data)
        result = self.perform("staff", self.profile.staff_code, "suspend", preview=suspend.data)
        self.assertEqual(result.status_code, 200, result.data)
        self.doctor.refresh_from_db()
        self.assertFalse(self.doctor.is_active)

    @override_settings(PORTAL_OTP_HMAC_KEY="synthetic-test-hmac-key-at-least-32-characters")
    def test_merge_blocks_unresolved_ticket_on_either_patient(self):
        self.issue()
        canonical = register_patient(facility=self.facility, registered_by=None,
            data={"name": "Other synthetic patient", "sex": "F", "dob": date(1991, 1, 1)})
        with transaction.atomic():
            _, summary = merge_services.inspect_pair(self.source, canonical, self.facility)
        self.assertIn("Unresolved walk-in tickets exist.", summary["blockers"])

    def test_doctor_role_revocation_and_privacy_block_actions(self):
        ticket = self.issue()
        WalkInTicket.objects.filter(pk=ticket.pk).update(status="waiting")
        self.client.force_authenticate(self.doctor)
        url = "/api/v1/queue/doctor/call-next/"
        role = RoleAssignment.objects.get(user=self.doctor)
        role.revoked_at = timezone.now()
        role.save(update_fields=["revoked_at"])
        self.assertEqual(self.client.post(url).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/queue/doctor/today/").status_code, 403)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "waiting")

    def test_stale_doctor_scope_rechecks_role_and_patient_privacy(self):
        ticket = self.issue()
        WalkInTicket.objects.filter(pk=ticket.pk).update(status="waiting")
        scope = QueueScope(self.doctor.pk, self.facility.pk, self.dept.pk, "emr.write")
        role = RoleAssignment.objects.get(user=self.doctor)
        role.revoked_at = timezone.now()
        role.save(update_fields=["revoked_at"])
        with self.assertRaises(PermissionDenied):
            queue.call_next(self.practitioner.pk, self.facility, scope=scope)
        RoleAssignment.objects.create(user=self.doctor, group=role.group, facility=self.facility,
            department=self.dept, valid_from=timezone.localdate())
        self.source.is_restricted = True
        self.source.save(update_fields=["is_restricted"])
        with self.assertRaises(queue.QueueError):
            queue.call_next(self.practitioner.pk, self.facility, scope=scope)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "waiting")

    def test_admin_fields_hide_credentials_and_payment(self):
        from django.contrib import admin
        from django.test import RequestFactory
        from apps.queue.models import DisplayBoard
        request = RequestFactory().get("/admin/", HTTP_X_FACILITY_CODE=self.facility.code)
        request.user = self.admin
        ticket_admin = admin.site._registry[WalkInTicket]
        self.assertNotIn("public_code", ticket_admin.get_readonly_fields(request))
        self.assertNotIn("payment_reference", ticket_admin.fields)
        self.assertNotIn("code", admin.site._registry[DisplayBoard].fields)
        self.assertFalse(ticket_admin.has_delete_permission(request))


@override_settings(PORTAL_OTP_HMAC_KEY="synthetic-test-hmac-key-at-least-32-characters")
class ConcurrentQueueLifecycleTests(QueueLifecycleFixture, TransactionTestCase):
    def race(self, first, second):
        barrier = Barrier(2, timeout=20)
        def run(fn):
            close_old_connections()
            try:
                barrier.wait()
                return fn()
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.submit(run, first), pool.submit(run, second)
            return a.result(timeout=40), b.result(timeout=40)

    def test_issue_and_deactivate_cannot_both_succeed(self):
        preview = self.schedule_preview().data
        def deactivate():
            c = APIClient(HTTP_X_FACILITY_CODE=self.facility.code)
            c.force_authenticate(get_user_model().objects.get(pk=self.admin.pk))
            return c.post(f"/api/v1/scheduling/schedules/{self.schedule.pk}/lifecycle/deactivate/",
                {"confirmation": preview["confirmation"], "reason": "availability_change", "confirmed": True},
                format="json").status_code == 200
        def issue():
            try:
                self.issue()
                return True
            except (queue.QueueError, PermissionDenied):
                return False
        deactivated, issued = self.race(deactivate, issue)
        self.assertNotEqual(deactivated, issued)

    def test_merge_approval_and_ticket_cannot_both_succeed(self):
        canonical = register_patient(facility=self.facility, registered_by=None,
            data={"name": "Canonical synthetic", "sex": "F", "dob": date(1991, 1, 1)})
        reviewer = self.staff("reviewer", "Hospital administrator")
        self.client.force_authenticate(self.admin)
        base = f"/api/v1/patients/{self.source.pk}/"
        body = {"canonical_id": str(canonical.pk), "reason": "Identity reviewed in person"}
        cache.clear()
        preview = self.client.post(base + "merge-preview/", body, format="json").data
        request = self.client.post(base + "merge-requests/",
            {**body, "confirmation": preview["confirmation"], "password": PASSWORD}, format="json")
        self.assertEqual(request.status_code, 200, request.data)
        rid = request.data["request_id"]
        self.client.force_authenticate(reviewer)
        preview = self.client.post(f"/api/v1/patients/merge-requests/{rid}/preview/", {}, format="json").data
        def approve():
            c = APIClient(HTTP_X_FACILITY_CODE=self.facility.code)
            c.force_authenticate(get_user_model().objects.get(pk=reviewer.pk))
            return c.post(f"/api/v1/patients/merge-requests/{rid}/approve/",
                {"confirmation": preview["confirmation"], "password": PASSWORD}, format="json").status_code == 200
        def issue():
            try:
                self.issue()
                return True
            except (queue.QueueError, PermissionDenied):
                return False
        merged, issued = self.race(approve, issue)
        self.assertNotEqual(merged, issued)
