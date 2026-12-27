"""Lifecycle authorization, confirmation and booking boundary regressions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, time, timedelta
from threading import Barrier

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient, APIRequestFactory

from apps.core.models import Department, Facility, LifecycleConfirmation, SecurityAuditEvent
from apps.core.modules import ensure_facility_modules
from apps.patients.services import register_patient
from apps.scheduling import services as scheduling
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.scope import SchedulingScope
from .models import ModulePermission, PractitionerProfile, RoleAssignment, RolePermission, StaffProfile
from .rbac import sync_rbac
from .sessions import issue_password_credential, issue_tokens

PASSWORD = "Synthetic-test-password-47"


class Fixture:
    def setUp(self):
        super().setUp()
        sync_rbac()
        self.facility = Facility.objects.create(code="B31", name="Synthetic hospital", group_code="B31")
        self.other = Facility.objects.create(code="B32", name="Other hospital", group_code="B32")
        ensure_facility_modules(self.facility)
        ensure_facility_modules(self.other)
        self.dept = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        self.other_dept = Department.objects.create(facility=self.facility, code="SURG", name="Surgery")
        self.root = get_user_model().objects.create_superuser(username="root", password=PASSWORD)
        StaffProfile.objects.create(user=self.root, staff_code="ROOT", full_name="Root", facility=self.facility)
        operations = Group.objects.create(name="Synthetic system operations")
        for permission in ModulePermission.objects.filter(code__in=["admin.read", "admin.write",
                                                                     "appointments.read", "appointments.write"]):
            RolePermission.objects.create(group=operations, permission=permission)
        RoleAssignment.objects.create(user=self.root, group=operations,
                                      facility=self.facility, valid_from=timezone.localdate())
        self.admin = self.staff("admin", "Hospital administrator")
        self.dept_admin = self.staff("dept-admin", "Hospital administrator", self.dept)
        self.doctor = self.staff("doctor", "Doctor", self.dept)
        self.profile = self.doctor.staff_profile
        self.practitioner = PractitionerProfile.objects.create(staff=self.profile, council="NMC", registration_no="TEST")
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE="B31")
        self.client.force_authenticate(self.root)

    def staff(self, code, role, department=None):
        user = get_user_model().objects.create_user(username=code, password=PASSWORD)
        StaffProfile.objects.create(user=user, staff_code=code, full_name=code,
                                    facility=self.facility, department=department)
        RoleAssignment.objects.create(user=user, group=Group.objects.get(name=role), facility=self.facility,
                                      department=department, valid_from=timezone.localdate())
        return user

    def path(self, kind, identifier, action):
        base = {"facility": "facilities", "department": "departments", "staff": "staff/accounts"}[kind]
        return f"/api/v1/{base}/{identifier}/lifecycle/{action}/"

    def preview(self, kind, identifier, action):
        return self.client.get(self.path(kind, identifier, action))

    def perform(self, kind, identifier, action, preview=None, **extra):
        if preview is None:
            preview = self.preview(kind, identifier, action).data
        body = {"confirmation": preview.get("confirmation"), "reason": "operational_change",
                "confirmed": True, "password": PASSWORD}
        body.update(extra)
        return self.client.post(self.path(kind, identifier, action), body, format="json")

    def slot(self):
        day = timezone.localdate() + timedelta(days=7)
        schedule = DoctorSchedule.objects.create(
            facility=self.facility, department=self.dept, practitioner=self.practitioner,
            weekday=scheduling.weekday_of(day), start_time=time(9), end_time=time(10),
            slot_minutes=30, valid_from=day)
        scheduling.generate_slots(day, day, facility_id=self.facility.pk)
        return Slot.objects.filter(schedule=schedule).first()

    def patient(self):
        return register_patient(facility=self.facility, registered_by=None,
            data={"name": "Synthetic lifecycle patient", "sex": "F", "dob": date(1990, 1, 1)})


class LifecycleTests(Fixture, TestCase):
    def test_facility_requires_system_admin_and_restores_without_cascades(self):
        empty = Facility.objects.create(code="B33", name="Empty", group_code="B33")
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.preview("facility", empty.pk, "deactivate").status_code, 403)
        self.client.force_authenticate(self.root)
        self.assertEqual(self.perform("facility", empty.pk, "deactivate").status_code, 200)
        empty.refresh_from_db()
        self.assertFalse(empty.is_active)
        self.assertEqual(self.perform("facility", empty.pk, "restore").status_code, 200)
        empty.refresh_from_db()
        self.assertTrue(empty.is_active)

    def test_facility_and_department_block_dependencies(self):
        for kind, pk in (("facility", self.facility.pk), ("department", self.dept.pk)):
            preview = self.preview(kind, pk, "deactivate")
            self.assertEqual(preview.status_code, 200)
            self.assertTrue(preview.data["blockers"])
            self.assertIsNone(preview.data["confirmation"])
        self.dept.refresh_from_db()
        self.assertTrue(self.dept.is_active)

    def test_department_scope_and_restore(self):
        empty = Department.objects.create(facility=self.facility, code="EMPTY", name="Empty")
        self.client.force_authenticate(self.dept_admin)
        self.assertEqual(self.preview("department", empty.pk, "deactivate").status_code, 403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.perform("department", empty.pk, "deactivate").status_code, 200)
        self.assertEqual(self.perform("department", empty.pk, "restore").status_code, 200)
        self.assertEqual(self.preview("department", Department.objects.create(
            facility=self.other, code="X", name="Other").pk, "deactivate").status_code, 403)

    def test_suspension_revokes_sessions_and_credentials(self):
        token = issue_tokens(self.doctor, "staff")
        issue_password_credential(self.doctor, "invite")
        self.assertEqual(self.perform("staff", "doctor", "suspend").status_code, 200)
        self.doctor.refresh_from_db()
        self.profile.refresh_from_db()
        self.assertFalse(self.doctor.is_active)
        self.assertIsNone(self.doctor.credential_digest)
        self.assertEqual(self.profile.status, StaffProfile.Status.SUSPENDED)
        self.client.force_authenticate(None)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.access_token}", HTTP_X_FACILITY_CODE="B31")
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.client.credentials()
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": str(token)}, format="json").status_code, 401)

    def test_reactivation_requires_current_roles_and_never_revives_revoked_roles(self):
        self.assertEqual(self.perform("staff", "doctor", "suspend").status_code, 200)
        role = RoleAssignment.objects.get(user=self.doctor)
        role.revoked_at = timezone.now()
        role.save(update_fields=["revoked_at"])
        self.assertEqual(self.preview("staff", "doctor", "reactivate").status_code, 409)
        role.refresh_from_db()
        self.assertIsNotNone(role.revoked_at)

    def test_reactivation_preserves_registration_and_existing_roles(self):
        self.practitioner.valid_until = timezone.localdate() - timedelta(days=1)
        self.practitioner.save(update_fields=["valid_until"])
        self.assertEqual(self.perform("staff", "doctor", "suspend").status_code, 200)
        self.assertEqual(self.perform("staff", "doctor", "reactivate").status_code, 200)
        self.practitioner.refresh_from_db()
        self.assertLess(self.practitioner.valid_until, timezone.localdate())
        self.assertFalse(RoleAssignment.objects.get(user=self.doctor).revoked_at)

    def test_departure_is_terminal_and_revokes_roles(self):
        preview = self.preview("staff", "doctor", "depart").data
        self.assertEqual(self.perform("staff", "doctor", "depart", preview, password="wrong").status_code, 403)
        self.assertEqual(self.perform("staff", "doctor", "depart", preview).status_code, 200)
        self.profile.refresh_from_db()
        self.assertEqual(self.profile.status, StaffProfile.Status.LEFT)
        self.assertIsNotNone(RoleAssignment.objects.get(user=self.doctor).revoked_at)
        self.assertEqual(self.preview("staff", "doctor", "reactivate").status_code, 409)

    def test_departure_blocks_future_appointments_and_keeps_history(self):
        slot = self.slot()
        appointment = Appointment.objects.create(patient=self.patient(), slot=slot, practitioner=self.practitioner,
            appointment_date=slot.start_at.date(), session_ends_at=slot.end_at, status=Appointment.Status.BOOKED)
        preview = self.preview("staff", "doctor", "depart").data
        self.assertTrue(preview["blockers"])
        self.assertIsNone(preview["confirmation"])
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.BOOKED)

    def test_protected_accounts_and_cross_department_denied(self):
        self.client.force_authenticate(self.dept_admin)
        self.assertEqual(self.preview("staff", "admin", "suspend").status_code, 403)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.preview("staff", "admin", "suspend").status_code, 403)
        self.doctor.is_superuser = True
        self.doctor.save(update_fields=["is_superuser"])
        self.assertEqual(self.preview("staff", "doctor", "suspend").status_code, 403)

    def test_confirmation_expiry_reuse_and_resource_binding(self):
        first = self.preview("staff", "doctor", "suspend").data
        self.assertEqual(self.perform("staff", "admin", "suspend", first).status_code, 409)
        self.assertEqual(self.perform("staff", "doctor", "suspend", first, confirmed=False).status_code, 400)
        self.assertEqual(self.perform("staff", "doctor", "suspend", first).status_code, 200)
        self.assertEqual(self.perform("staff", "doctor", "suspend", first).status_code, 409)
        second = self.preview("staff", "doctor", "reactivate").data
        LifecycleConfirmation.objects.filter(action="staff.lifecycle.reactivate").update(expires_at=timezone.now())
        self.assertEqual(self.perform("staff", "doctor", "reactivate", second).status_code, 409)

    def test_changed_dependencies_invalidate_preview(self):
        preview = self.preview("staff", "doctor", "depart").data
        self.slot()
        self.assertEqual(self.perform("staff", "doctor", "depart", preview).status_code, 409)

    def test_audit_has_one_safe_event(self):
        self.assertEqual(self.perform("staff", "doctor", "suspend", reason="security_concern").status_code, 200)
        events = SecurityAuditEvent.objects.filter(action="staff.lifecycle.suspend")
        self.assertEqual(events.count(), 1)
        event = events.get()
        self.assertEqual(event.actor_id, self.root.pk)
        self.assertEqual(event.facility_id, self.facility.pk)
        self.assertEqual(event.metadata, {"previous": "active", "new": "suspended",
            "reason_code": "security_concern", "department_id": self.dept.pk})

    def test_legacy_status_cannot_bypass_confirmation(self):
        self.assertEqual(self.client.patch("/api/v1/staff/accounts/doctor/status/",
            {"is_active": False}, format="json").status_code, 400)

    def test_department_inactive_filter_requires_facility_wide_scope(self):
        Department.objects.filter(pk=self.other_dept.pk).update(is_active=False)
        self.assertIn("SURG", [r["code"] for r in self.client.get(
            "/api/v1/departments/?include_inactive=true").data])
        self.client.force_authenticate(self.dept_admin)
        self.assertEqual([r["code"] for r in self.client.get(
            "/api/v1/departments/?include_inactive=true").data], ["MED"])


@override_settings(PORTAL_FACILITY_CODE="A01")
class ConcurrentDepartureTests(Fixture, TransactionTestCase):
    def test_booking_and_departure_cannot_both_succeed(self):
        slot, patient = self.slot(), self.patient()
        preview = self.preview("staff", "doctor", "depart").data
        barrier = Barrier(2)

        def depart():
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(self.root)
                client.credentials(HTTP_X_FACILITY_CODE="B31")
                barrier.wait(timeout=10)
                return client.post(self.path("staff", "doctor", "depart"), {
                    "confirmation": preview["confirmation"], "reason": "employment_change",
                    "confirmed": True, "password": PASSWORD}, format="json").status_code
            finally:
                close_old_connections()

        def book():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                scope = SchedulingScope(self.facility.pk, actor=self.root, permission="appointments.write")
                scheduling.book(patient.pk, slot.pk, scope=scope)
                return True
            except scheduling.BookingError:
                return False
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.submit(depart), pool.submit(book)
            status, booked = a.result(timeout=30), b.result(timeout=30)
        self.assertIn(status, (200, 409))
        self.assertNotEqual(status == 200, booked)
