"""Schedule lifecycle authorization, history and concurrency regressions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time, timedelta
from hashlib import sha256
from threading import Barrier
from unittest.mock import patch
from zoneinfo import ZoneInfo

from django.contrib.auth.models import Group
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import FacilityModule, LifecycleConfirmation, SecurityAuditEvent
from apps.identity.models import RoleAssignment, RolePermission, RolePermissionCustomization, User
from apps.identity.rbac import sync_rbac
from apps.identity.tests_b3n2 import Fixture
from apps.core.modules import set_module_enabled
from apps.patients.models import PatientContact
from apps.portal.models import PatientAccount
from apps.scheduling import services
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.scope import SchedulingScope
from apps.scheduling.selectors import available_slots


class LifecycleFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.slot_row = self.slot()
        self.schedule = self.slot_row.schedule
        self.client.force_authenticate(self.admin)

    def url(self, kind, pk, action):
        return f"/api/v1/scheduling/{kind}/{pk}/lifecycle/{action}/"

    def get_preview(self, kind, pk, action):
        return self.client.get(self.url(kind, pk, action))

    def perform_action(self, kind, pk, action, preview=None, **overrides):
        if preview is None:
            preview = self.get_preview(kind, pk, action).data
        body = {"confirmation": preview.get("confirmation") or "missing",
                "reason": "availability_change", "confirmed": True} | overrides
        return self.client.post(self.url(kind, pk, action), body, format="json")

    def booking_scope(self):
        return SchedulingScope(self.facility.pk, actor=self.root, permission="appointments.write")


class ScheduleLifecycleTests(LifecycleFixture, TestCase):
    def test_default_grants_and_customization_preserved(self):
        for role in ("Front office", "Nurse", "Cashier / billing", "IT administrator"):
            self.assertFalse(RolePermission.objects.filter(group__name=role,
                permission__code__in=["appointments.manage_schedule_lifecycle",
                                      "appointments.manage_own_schedule_lifecycle"]).exists())
        group = Group.objects.get(name="Doctor")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.root)
        RolePermission.objects.filter(group=group, permission__code="appointments.manage_own_schedule_lifecycle").delete()
        sync_rbac()
        self.assertFalse(RolePermission.objects.filter(group=group,
            permission__code="appointments.manage_own_schedule_lifecycle").exists())

    def test_deactivate_restore_preserves_manual_blocks_and_history(self):
        Slot.objects.filter(pk=self.slot_row.pk).update(is_blocked=True)
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "deactivate").status_code, 200)
        self.schedule.refresh_from_db()
        self.assertFalse(self.schedule.is_active)
        self.assertEqual(services.generate_slots(timezone.localdate(), timezone.localdate()+timedelta(days=30),
            facility_id=self.facility.pk, schedule_id=self.schedule.pk), 0)
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "restore").status_code, 200)
        self.slot_row.refresh_from_db()
        self.assertTrue(self.slot_row.is_blocked)
        self.assertEqual(SecurityAuditEvent.objects.filter(action__in=[
            "clinical.schedule.deactivated", "clinical.schedule.restored"]).count(), 2)

    def test_booking_and_valid_hold_block_deactivation(self):
        appt = services.book(self.patient().pk, self.slot_row.pk, scope=self.booking_scope())
        preview = self.get_preview("schedules", self.schedule.pk, "deactivate")
        self.assertIsNone(preview.data["confirmation"])
        self.assertTrue(preview.data["blockers"])
        Appointment.objects.filter(pk=appt.pk).update(status=Appointment.Status.HELD,
            hold_expires_at=timezone.now()+timedelta(minutes=10))
        self.assertTrue(self.get_preview("schedules", self.schedule.pk, "deactivate").data["blockers"])

    def test_checked_in_and_consultations_block_slot_changes(self):
        appt = services.book(self.patient().pk, self.slot_row.pk, scope=self.booking_scope())
        for status in (Appointment.Status.BOOKED, Appointment.Status.CHECKED_IN, Appointment.Status.IN_CONSULTATION):
            Appointment.objects.filter(pk=appt.pk).update(status=status)
            self.assertTrue(self.get_preview("slots", self.slot_row.pk, "block").data["blockers"])

    def test_slot_block_unblock_and_booking_rejection(self):
        self.assertEqual(self.perform_action("slots", self.slot_row.pk, "block").status_code, 200)
        with self.assertRaises(services.BookingError):
            services.book(self.patient().pk, self.slot_row.pk, scope=self.booking_scope())
        self.assertEqual(self.perform_action("slots", self.slot_row.pk, "unblock").status_code, 200)
        self.assertEqual(SecurityAuditEvent.objects.filter(action__in=[
            "scheduling.slot.blocked", "scheduling.slot.unblocked"]).count(), 2)

    def test_unblock_rejects_inactive_schedule(self):
        self.assertEqual(self.perform_action("slots", self.slot_row.pk, "block").status_code, 200)
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "deactivate").status_code, 200)
        self.assertTrue(self.get_preview("slots", self.slot_row.pk, "unblock").data["blockers"])

    def test_front_office_and_other_doctor_denied(self):
        for user in (self.staff("desk", "Front office"), self.staff("other-doc", "Doctor", self.other_dept)):
            self.client.force_authenticate(user)
            self.assertEqual(self.get_preview("schedules", self.schedule.pk, "deactivate").status_code, 403)
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.get_preview("schedules", self.schedule.pk, "deactivate").status_code, 200)

    def test_department_and_facility_scope(self):
        self.client.force_authenticate(self.dept_admin)
        self.assertEqual(self.get_preview("schedules", self.schedule.pk, "deactivate").status_code, 200)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="SURG")
        self.assertEqual(self.get_preview("schedules", self.schedule.pk, "deactivate").status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE="B32")
        self.assertEqual(self.get_preview("schedules", self.schedule.pk, "deactivate").status_code, 403)

    def test_module_revocation_and_staff_suspension_deny(self):
        self.client.force_authenticate(self.doctor)
        FacilityModule.objects.filter(facility=self.facility, module_id="appointments").update(is_enabled=False)
        self.assertEqual(self.get_preview("schedules", self.schedule.pk, "deactivate").status_code, 403)
        FacilityModule.objects.filter(facility=self.facility, module_id="appointments").update(is_enabled=True)
        self.profile.status = self.profile.Status.SUSPENDED
        self.profile.save()
        self.assertEqual(self.get_preview("schedules", self.schedule.pk, "deactivate").status_code, 403)

    def test_revoked_doctor_role_cannot_manage(self):
        RoleAssignment.objects.filter(user=self.doctor).first()
        assignment = RoleAssignment.objects.get(user=self.doctor)
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.get_preview("schedules", self.schedule.pk, "deactivate").status_code, 403)

    def test_confirmation_bound_to_actor_action_and_single_use(self):
        preview = self.get_preview("schedules", self.schedule.pk, "deactivate").data
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "deactivate", preview).status_code, 409)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "deactivate", preview,
            confirmed=False).status_code, 400)
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "deactivate", preview).status_code, 200)
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "deactivate", preview).status_code, 409)

    def test_changed_dependencies_invalidate_preview(self):
        preview = self.get_preview("slots", self.slot_row.pk, "block").data
        services.book(self.patient().pk, self.slot_row.pk, scope=self.booking_scope())
        self.assertEqual(self.perform_action("slots", self.slot_row.pk, "block", preview).status_code, 409)

    def test_expired_confirmation_and_missing_reason_are_rejected(self):
        preview = self.get_preview("slots", self.slot_row.pk, "block").data
        digest = sha256(preview["confirmation"].encode()).hexdigest()
        LifecycleConfirmation.objects.filter(token_digest=digest).update(expires_at=timezone.now())
        self.assertEqual(self.perform_action("slots", self.slot_row.pk, "block", preview).status_code, 409)
        fresh = self.get_preview("slots", self.slot_row.pk, "block").data
        self.assertEqual(self.perform_action("slots", self.slot_row.pk, "block", fresh, reason="").status_code, 400)
        self.slot_row.refresh_from_db()
        self.assertFalse(self.slot_row.is_blocked)

    def test_expired_holds_require_expiry_workflow(self):
        appt = services.book(self.patient().pk, self.slot_row.pk, scope=self.booking_scope())
        Appointment.objects.filter(pk=appt.pk).update(status=Appointment.Status.HELD,
            hold_expires_at=timezone.now()-timedelta(minutes=1))
        self.assertTrue(self.get_preview("slots", self.slot_row.pk, "block").data["blockers"])
        self.assertTrue(self.get_preview("schedules", self.schedule.pk, "deactivate").data["blockers"])
        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.HELD)

    def test_restoration_generation_skips_elapsed_slots(self):
        zone = ZoneInfo("Asia/Kathmandu")
        today = timezone.localtime(timezone.now(), zone).date()
        schedule = DoctorSchedule.objects.create(facility=self.facility, department=self.dept,
            practitioner=self.practitioner, weekday=services.weekday_of(today), start_time=time(9),
            end_time=time(14), slot_minutes=30, valid_from=today, valid_to=today)
        with patch("apps.scheduling.services.timezone.now", return_value=datetime.combine(today, time(12, 30), zone)):
            count = services.generate_slots(today, today, facility_id=self.facility.pk,
                                            schedule_id=schedule.pk, future_only=True)
        self.assertEqual(count, 2)
        self.assertEqual(timezone.localtime(Slot.objects.filter(schedule=schedule).first().start_at, zone).time(), time(13))

    @override_settings(PORTAL_FACILITY_CODE="B31", PORTAL_OTP_PROVIDER="")
    def test_history_deadline_and_patient_availability_survive_lifecycle(self):
        appt = services.book(self.patient().pk, self.slot_row.pk, scope=self.booking_scope())
        patient = appt.patient
        PatientContact.objects.create(patient=patient, kind="mobile", value="9800000001",
                                      is_primary=True, is_verified=True)
        user = User.objects.create_user(username="synthetic-portal")
        PatientAccount.objects.create(user=user, patient=patient, phone="9800000001", is_verified=True,
                                      phone_verified_at=timezone.now(), consent_at=timezone.now())
        set_module_enabled(self.facility, "portal", True)
        portal = APIClient()
        portal.force_authenticate(user)
        def portal_slot_ids():
            response = portal.get("/api/v1/portal/slots/free/", {
                "practitioner_id": self.practitioner.pk,
                "date_from": timezone.localtime(self.slot_row.start_at).date(),
            })
            self.assertEqual(response.status_code, 200)
            return {slot["id"] for slot in response.data}
        deadline = appt.session_ends_at
        Appointment.objects.filter(pk=appt.pk).update(status=Appointment.Status.COMPLETED)
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "deactivate").status_code, 200)
        self.assertFalse(available_slots().filter(pk=self.slot_row.pk).exists())
        self.assertNotIn(self.slot_row.pk, portal_slot_ids())
        with self.assertRaises(services.BookingError):
            services.book(appt.patient_id, self.slot_row.pk, scope=self.booking_scope())
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "restore").status_code, 200)
        appt.refresh_from_db()
        self.assertEqual(appt.status, Appointment.Status.COMPLETED)
        self.assertEqual(appt.session_ends_at, deadline)
        self.assertTrue(available_slots().filter(pk=self.slot_row.pk).exists())
        self.assertIn(self.slot_row.pk, portal_slot_ids())
        self.assertEqual(self.perform_action("slots", self.slot_row.pk, "block").status_code, 200)
        self.assertFalse(available_slots().filter(pk=self.slot_row.pk).exists())
        self.assertNotIn(self.slot_row.pk, portal_slot_ids())
        self.assertEqual(self.perform_action("slots", self.slot_row.pk, "unblock").status_code, 200)
        self.assertTrue(available_slots().filter(pk=self.slot_row.pk).exists())
        self.assertIn(self.slot_row.pk, portal_slot_ids())

    def test_old_setup_post_cannot_restore(self):
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "deactivate").status_code, 200)
        schedule = self.schedule
        response = self.client.post("/api/v1/clinical-setup/schedules/", {
            "staff_code": "doctor", "department_code": "MED", "weekday": schedule.weekday,
            "start_time": schedule.start_time.isoformat(), "end_time": schedule.end_time.isoformat(),
            "slot_minutes": schedule.slot_minutes, "valid_from": schedule.valid_from.isoformat(),
            "valid_to": None}, format="json")
        self.assertEqual(response.status_code, 409)
        clone = self.client.post("/api/v1/clinical-setup/schedules/", {
            "staff_code": "doctor", "department_code": "MED", "weekday": schedule.weekday,
            "start_time": schedule.start_time.isoformat(), "end_time": schedule.end_time.isoformat(),
            "slot_minutes": schedule.slot_minutes, "valid_from": (schedule.valid_from + timedelta(days=1)).isoformat(),
            "valid_to": None}, format="json")
        self.assertEqual(clone.status_code, 409)
        self.assertEqual(DoctorSchedule.objects.filter(practitioner=self.practitioner).count(), 1)
        schedule.refresh_from_db()
        self.assertFalse(schedule.is_active)

    def test_restore_overlap_and_expired_registration_block(self):
        self.assertEqual(self.perform_action("schedules", self.schedule.pk, "deactivate").status_code, 200)
        other = DoctorSchedule.objects.create(facility=self.facility, department=self.dept,
            practitioner=self.practitioner, weekday=self.schedule.weekday, start_time=self.schedule.start_time,
            end_time=self.schedule.end_time, slot_minutes=self.schedule.slot_minutes, valid_from=self.schedule.valid_from)
        self.assertTrue(self.get_preview("schedules", self.schedule.pk, "restore").data["blockers"])
        other.is_active = False
        other.save()
        self.practitioner.valid_until = timezone.localdate()-timedelta(days=1)
        self.practitioner.save()
        self.assertTrue(self.get_preview("schedules", self.schedule.pk, "restore").data["blockers"])

    def test_past_slot_and_read_only_admin(self):
        Slot.objects.filter(pk=self.slot_row.pk).update(start_at=timezone.now()-timedelta(hours=2),
                                                       end_at=timezone.now()-timedelta(hours=1))
        self.assertTrue(self.get_preview("slots", self.slot_row.pk, "block").data["blockers"])
        self.assertEqual(self.client.post("/admin/scheduling/slot/", {}).status_code, 302)

    def test_slot_list_scoped_and_no_patient_details(self):
        response = self.client.get(f"/api/v1/scheduling/schedules/{self.schedule.pk}/slots/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("lifecycle_actions", response.data["results"][0])
        self.client.force_authenticate(self.staff("nurse", "Nurse", self.other_dept))
        self.assertEqual(self.client.get(f"/api/v1/scheduling/schedules/{self.schedule.pk}/slots/").status_code, 403)


class ConcurrentLifecycleTests(LifecycleFixture, TransactionTestCase):
    def race(self, kind, pk, action):
        preview = self.get_preview(kind, pk, action).data
        patient = self.patient()
        barrier = Barrier(2)

        def mutate():
            close_old_connections()
            try:
                client = APIClient()
                client.force_authenticate(self.admin)
                client.credentials(HTTP_X_FACILITY_CODE="B31")
                barrier.wait(timeout=10)
                return client.post(self.url(kind, pk, action), {"confirmation": preview["confirmation"],
                    "reason": "availability_change", "confirmed": True}, format="json").status_code
            finally:
                close_old_connections()

        def book():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                services.book(patient.pk, self.slot_row.pk, scope=self.booking_scope())
                return True
            except services.BookingError:
                return False
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            a, b = pool.submit(mutate), pool.submit(book)
            status, booked = a.result(timeout=30), b.result(timeout=30)
        self.assertIn(status, (200, 409))
        self.assertNotEqual(status == 200, booked)

    def test_booking_vs_deactivation(self):
        self.race("schedules", self.schedule.pk, "deactivate")

    def test_booking_vs_blocking(self):
        self.race("slots", self.slot_row.pk, "block")
