import datetime as dt
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied
from rest_framework.test import APIClient

from apps.core.models import Department, Facility, SecurityAuditEvent
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac
from apps.portal.tests_helpers import make_verified_account
from . import services
from .models import Appointment, DoctorSchedule, Slot
from .scope import SchedulingScope, patient_scope
from .selectors import bookable_doctors, eligible_slots
from .tests_helpers import activate_doctor


def fixtures():
    sync_rbac()
    facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
    other = Facility.objects.create(code="B02", name="Branch", group_code="B02")
    med = Department.objects.create(facility=facility, code="MED", name="Medicine")
    surg = Department.objects.create(facility=facility, code="SURG", name="Surgery")
    branch = Department.objects.create(facility=other, code="MED", name="Medicine")
    day = timezone.localdate() + dt.timedelta(days=7)
    doctors, schedules = [], []
    for index, department in enumerate((med, surg, branch), 1):
        staff = StaffProfile.objects.create(staff_code=f"D{index}", full_name=f"Doctor {index}",
            facility=department.facility, department=department)
        activate_doctor(staff)
        doctor = PractitionerProfile.objects.create(staff=staff, council="NMC", registration_no=f"TEST-{index}")
        schedule = DoctorSchedule.objects.create(facility=department.facility, department=department,
            practitioner=doctor, weekday=services.weekday_of(day), start_time=dt.time(9),
            end_time=dt.time(10), slot_minutes=15, valid_from=day)
        doctors.append(doctor)
        schedules.append(schedule)
    services.generate_slots(day, day)
    slots = [list(Slot.objects.filter(schedule=s).order_by("start_at")) for s in schedules]
    users = []
    for name, department in (("desk", None), ("med-desk", med)):
        user = get_user_model().objects.create_user(username=name)
        StaffProfile.objects.create(user=user, staff_code=name, full_name=name,
                                   facility=facility, department=department)
        RoleAssignment.objects.create(user=user, group=Group.objects.get(name="Front office"),
            facility=facility, department=department, valid_from=timezone.localdate())
        users.append(user)
    account = make_verified_account(name="Synthetic Patient One", sex="F", dob=dt.date(1990, 1, 1), phone="9800000011")
    second = make_verified_account(name="Synthetic Patient Two", sex="M", dob=dt.date(1991, 1, 1), phone="9800000012")
    return facility, other, med, surg, doctors, schedules, slots, users, account, second, day


@override_settings(PORTAL_FACILITY_CODE="A01", DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo", PORTAL_DEMO_CONFIRMATION_ENABLED=True)
class SchedulingSecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        (cls.facility, cls.other, cls.med, cls.surg, cls.doctors, cls.schedules,
         cls.slots, cls.users, cls.account, cls.second, cls.day) = fixtures()

    def scope(self, department=None):
        user = self.users[1] if department else self.users[0]
        return SchedulingScope(self.facility.pk, department_id=department.pk if department else None,
                               actor=user, permission="appointments.write")

    def book(self, index=0, slot=0, scope=None):
        return services.book(self.account.patient_id, self.slots[index][slot].pk, scope=scope or self.scope())

    def test_facility_wide_and_department_scopes(self):
        self.assertEqual(self.book(1).slot.department_id, self.surg.pk)
        with self.assertRaises(PermissionDenied):
            self.book(1, 1, self.scope(self.med))
        with self.assertRaises(PermissionDenied):
            self.book(2)

    def test_department_grant_cannot_be_promoted_to_facility(self):
        scope = SchedulingScope(self.facility.pk, actor=self.users[1], permission="appointments.write")
        with self.assertRaises(PermissionDenied):
            self.book(scope=scope)

    def test_revoked_staff_grant_rechecked_in_service(self):
        scope = self.scope()
        assignment = RoleAssignment.objects.get(user=self.users[0])
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        with self.assertRaises(PermissionDenied):
            self.book(scope=scope)

    def test_destination_and_original_are_both_scoped(self):
        original = self.book(1)
        with self.assertRaises(PermissionDenied):
            services.reschedule(original.pk, self.slots[0][0].pk, scope=self.scope(self.med))
        self.assertEqual(Appointment.objects.get(pk=original.pk).status, "booked")
        original = self.book()
        with self.assertRaises(PermissionDenied):
            services.reschedule(original.pk, self.slots[1][1].pk, scope=self.scope(self.med))
        self.assertEqual(Appointment.objects.get(pk=original.pk).status, "booked")

    def test_reschedule_rejects_other_practitioner_and_rolls_back(self):
        original = self.book()
        with self.assertRaises(services.BookingError):
            services.reschedule(original.pk, self.slots[1][0].pk, scope=self.scope())
        original.refresh_from_db()
        self.assertEqual(original.status, "booked")

    def test_patient_cannot_book_or_cancel_as_another(self):
        with self.assertRaises(PermissionDenied):
            services.book(self.second.patient_id, self.slots[0][0].pk, "online", scope=patient_scope(self.account))
        original = services.book(self.second.patient_id, self.slots[0][0].pk, "online", scope=patient_scope(self.second))
        with self.assertRaises(PermissionDenied):
            services.cancel(original.pk, "test", scope=patient_scope(self.account))

    def test_staff_cannot_create_online_or_confirm_a_hold(self):
        with self.assertRaises(services.BookingError):
            services.book(self.account.patient_id, self.slots[0][0].pk, "online", scope=self.scope())
        held = services.book(self.account.patient_id, self.slots[0][0].pk, "online", scope=patient_scope(self.account))
        client = APIClient()
        client.force_authenticate(self.users[0])
        client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.assertEqual(client.post(f"/api/v1/scheduling/appointments/{held.pk}/confirm/").status_code, 403)
        with self.assertRaises(services.BookingError):
            services.confirm(held.pk, scope=self.scope(), demo=True)

    def test_counter_phone_and_walk_in_remain_available(self):
        for channel, patient, slot in (("counter", self.account, self.slots[0][0]),
                ("phone", self.account, self.slots[1][0]), ("walk_in", self.second, self.slots[0][1])):
            appt = services.book(patient.patient_id, slot.pk, channel, scope=self.scope())
            self.assertEqual(appt.status, "booked")

    def test_inactive_staff_and_revoked_doctor_are_not_discoverable_or_bookable(self):
        doctor = self.doctors[0]
        assignment = RoleAssignment.objects.get(user=doctor.staff.user)
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        self.assertFalse(eligible_slots().filter(pk=self.slots[0][0].pk).exists())
        self.assertNotIn(doctor.pk, bookable_doctors(facility_id=self.facility.pk).values_list("pk", flat=True))
        with self.assertRaises(services.BookingError):
            self.book()

    def test_stale_slot_rejected_for_inactive_records_and_registration(self):
        for model, pk, changes in (
            (StaffProfile, self.doctors[0].staff_id, {"status": "left"}),
            (Department, self.med.pk, {"is_active": False}),
            (Facility, self.facility.pk, {"is_active": False}),
            (DoctorSchedule, self.schedules[0].pk, {"is_active": False}),
            (PractitionerProfile, self.doctors[0].pk, {"valid_until": self.day - dt.timedelta(days=1)}),
            (Slot, self.slots[0][0].pk, {"is_blocked": True}),
        ):
            with self.subTest(model=model.__name__):
                previous = model.objects.filter(pk=pk).values(*changes).get()
                model.objects.filter(pk=pk).update(**changes)
                self.assertFalse(eligible_slots().filter(pk=self.slots[0][0].pk).exists())
                with self.assertRaises((services.BookingError, PermissionDenied)):
                    self.book()
                model.objects.filter(pk=pk).update(**previous)

    def test_registration_must_cover_appointment_date(self):
        PractitionerProfile.objects.filter(pk=self.doctors[0].pk).update(valid_until=self.day - dt.timedelta(days=1))
        self.assertFalse(eligible_slots().filter(pk=self.slots[0][0].pk).exists())

    def test_schedule_validity_and_malformed_slot_are_rechecked(self):
        DoctorSchedule.objects.filter(pk=self.schedules[0].pk).update(
            valid_from=self.day - dt.timedelta(days=2), valid_to=self.day - dt.timedelta(days=1))
        with self.assertRaises(services.BookingError):
            self.book()
        DoctorSchedule.objects.filter(pk=self.schedules[0].pk).update(valid_to=None)
        Slot.objects.filter(pk=self.slots[0][0].pk).update(end_at=self.slots[0][0].end_at + dt.timedelta(minutes=1))
        self.assertFalse(eligible_slots().filter(pk=self.slots[0][0].pk).exists())

    def test_scoped_generation_is_idempotent_and_preserves_bookings(self):
        appt = self.book()
        self.assertEqual(services.generate_slots(self.day, self.day, facility_id=self.facility.pk,
            department_id=self.med.pk, practitioner_id=self.doctors[0].pk, schedule_id=self.schedules[0].pk), 0)
        self.assertEqual(Appointment.objects.get(pk=appt.pk).status, "booked")
        self.assertEqual(services.generate_slots(self.day, self.day, facility_id=self.other.pk,
            practitioner_id=self.doctors[0].pk), 0)

    def test_doctor_self_setup_does_not_generate_other_schedules(self):
        other = DoctorSchedule.objects.create(facility=self.facility, department=self.surg,
            practitioner=self.doctors[1], weekday=services.weekday_of(self.day),
            start_time=dt.time(11), end_time=dt.time(12), slot_minutes=15, valid_from=self.day)
        client = APIClient()
        client.force_authenticate(self.doctors[0].staff.user)
        client.credentials(HTTP_X_FACILITY_CODE="A01")
        response = client.post("/api/v1/clinical-setup/schedules/?scope=self", {
            "weekday": services.weekday_of(self.day), "start_time": "11:00", "end_time": "12:00",
            "slot_minutes": 15, "valid_from": self.day.isoformat(),
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertGreater(response.data["slots_created"], 0)
        self.assertFalse(Slot.objects.filter(schedule=other).exists())

    def test_check_in_rejects_ineligible_practitioner(self):
        appt = self.book()
        StaffProfile.objects.filter(pk=self.doctors[0].staff_id).update(status="left")
        with self.assertRaises(services.BookingError):
            services.check_in(appt.pk, scope=self.scope())
        appt.refresh_from_db()
        self.assertEqual(appt.status, "booked")

    def test_overlapping_schedule_and_excessive_generation_rejected(self):
        schedule = DoctorSchedule.objects.create(facility=self.facility, department=self.med,
            practitioner=self.doctors[0], weekday=services.weekday_of(self.day), start_time=dt.time(9, 30),
            end_time=dt.time(10, 30), slot_minutes=15, valid_from=self.day)
        with self.assertRaises(ValidationError):
            services.generate_slots(self.day, self.day, facility_id=self.facility.pk, schedule_id=schedule.pk)
        with self.assertRaises(ValidationError):
            services.generate_slots(self.day, self.day + dt.timedelta(days=61))

    def test_no_show_exact_deadline_and_snapshot(self):
        appt = self.book()
        deadline = appt.session_ends_at + dt.timedelta(minutes=30)
        DoctorSchedule.objects.filter(pk=self.schedules[0].pk).update(end_time=dt.time(12))
        self.assertFalse(services.can_mark_no_show(appt, deadline - dt.timedelta(microseconds=1)))
        self.assertTrue(services.can_mark_no_show(appt, deadline))
        with patch("apps.scheduling.services.timezone.now", return_value=deadline - dt.timedelta(microseconds=1)):
            with self.assertRaises(services.BookingError):
                services.mark_no_show(appt.pk, scope=self.scope())
        with patch("apps.scheduling.services.timezone.now", return_value=deadline):
            services.mark_no_show(appt.pk, scope=self.scope())
        self.assertTrue(SecurityAuditEvent.objects.filter(action="appointment.no_show", resource_id=str(appt.pk)).exists())

    def test_automatic_no_show_is_repeat_safe_and_excludes_other_states(self):
        appt = self.book()
        deadline = appt.session_ends_at + dt.timedelta(minutes=30)
        with patch("apps.scheduling.services.timezone.now", return_value=deadline):
            self.assertEqual(services.mark_no_shows(), 1)
            self.assertEqual(services.mark_no_shows(), 0)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="appointment.no_show", resource_id=str(appt.pk)).exists())
        for state in ("checked_in", "in_consultation", "completed", "cancelled", "expired", "rescheduled", "held"):
            appt.status = state
            self.assertFalse(services.can_mark_no_show(appt, deadline))

    def test_invalid_transitions_and_consultation_ownership(self):
        appt = self.book()
        with self.assertRaises(services.BookingError):
            services.start_consultation(appt.pk, scope=self.scope())
        with patch("apps.scheduling.services.timezone.now", return_value=appt.slot.start_at):
            services.check_in(appt.pk, scope=self.scope())
        doctor = self.doctors[1]
        scope = SchedulingScope(self.facility.pk, practitioner_id=doctor.pk,
            actor=doctor.staff.user, permission="emr.write")
        with self.assertRaises(PermissionDenied):
            services.start_consultation(appt.pk, scope=scope)

    def test_demo_cannot_confirm_in_production(self):
        appt = services.book(self.account.patient_id, self.slots[0][0].pk, "online", scope=patient_scope(self.account))
        with override_settings(HMS_ENVIRONMENT="production"):
            with self.assertRaises(services.BookingError):
                services.confirm(appt.pk, scope=patient_scope(self.account), demo=True)
        appt.refresh_from_db()
        self.assertEqual(appt.status, "held")

    @override_settings(DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo", PORTAL_DEMO_CONFIRMATION_ENABLED=True)
    def test_expired_demo_hold_is_not_confirmed(self):
        appt = services.book(self.account.patient_id, self.slots[0][0].pk, "online", scope=patient_scope(self.account))
        Appointment.objects.filter(pk=appt.pk).update(hold_expires_at=timezone.now() - dt.timedelta(seconds=1))
        with self.assertRaises(services.BookingError):
            services.confirm(appt.pk, scope=patient_scope(self.account), demo=True)
        appt.refresh_from_db()
        self.assertEqual(appt.status, "expired")


@override_settings(PORTAL_FACILITY_CODE="A01", DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo", PORTAL_DEMO_CONFIRMATION_ENABLED=True)
class SchedulingConcurrencyTests(TransactionTestCase):
    def setUp(self):
        (self.facility, _, _, _, _, self.schedules, self.slots, self.users,
         self.account, self.second, self.day) = fixtures()

    def parallel(self, *functions):
        barrier = Barrier(len(functions))
        def run(fn):
            close_old_connections()
            try:
                barrier.wait(timeout=15)
                fn()
                return "ok"
            except (services.BookingError, PermissionDenied):
                return "conflict"
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=len(functions)) as pool:
            return list(pool.map(run, functions))

    def desk(self):
        return SchedulingScope(self.facility.pk, actor=self.users[0], permission="appointments.write")

    def test_staff_and_patient_compete_for_same_slot(self):
        slot = self.slots[0][0].pk
        results = self.parallel(
            lambda: services.book(self.second.patient_id, slot, scope=self.desk()),
            lambda: services.book(self.account.patient_id, slot, "online", scope=patient_scope(self.account)),
        )
        self.assertCountEqual(results, ["ok", "conflict"])
        self.assertEqual(Appointment.objects.filter(slot_id=slot, status__in=Appointment.ACTIVE).count(), 1)

    def test_same_patient_different_slots_cannot_double_book(self):
        results = self.parallel(*[
            lambda slot=slot: services.book(self.account.patient_id, slot.pk, scope=self.desk())
            for slot in self.slots[0][:2]
        ])
        self.assertCountEqual(results, ["ok", "conflict"])

    @override_settings(DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo", PORTAL_DEMO_CONFIRMATION_ENABLED=True)
    def test_concurrent_confirmation_is_single_transition(self):
        appt = services.book(self.account.patient_id, self.slots[0][0].pk, "online", scope=patient_scope(self.account))
        results = self.parallel(*[lambda: services.confirm(appt.pk, scope=patient_scope(self.account), demo=True)] * 2)
        self.assertCountEqual(results, ["ok", "conflict"])
        appt.refresh_from_db()
        self.assertEqual(appt.status, "booked")

    def test_concurrent_generation_is_idempotent(self):
        Slot.objects.filter(schedule=self.schedules[0]).delete()
        def generate():
            services.generate_slots(self.day, self.day, facility_id=self.facility.pk, schedule_id=self.schedules[0].pk)
        self.assertEqual(self.parallel(generate, generate), ["ok", "ok"])
        self.assertEqual(Slot.objects.filter(schedule=self.schedules[0]).count(), 4)

    def test_reschedule_competes_with_booking_without_losing_original(self):
        original = services.book(self.account.patient_id, self.slots[0][0].pk, scope=self.desk())
        target = self.slots[0][1].pk
        results = self.parallel(
            lambda: services.reschedule(original.pk, target, scope=self.desk()),
            lambda: services.book(self.second.patient_id, target, scope=self.desk()),
        )
        self.assertCountEqual(results, ["ok", "conflict"])
        original.refresh_from_db()
        self.assertEqual(original.status, "rescheduled" if results[0] == "ok" else "booked")
        self.assertEqual(Appointment.objects.filter(slot_id=target, status__in=Appointment.ACTIVE).count(), 1)

    def test_cancel_competes_with_booking_for_same_slot(self):
        original = services.book(self.account.patient_id, self.slots[0][0].pk, scope=self.desk())
        results = self.parallel(
            lambda: services.cancel(original.pk, "Test cancellation", scope=self.desk()),
            lambda: services.book(self.second.patient_id, self.slots[0][0].pk, scope=self.desk()),
        )
        self.assertEqual(results[0], "ok")
        original.refresh_from_db()
        self.assertEqual(original.status, "cancelled")
        self.assertLessEqual(Appointment.objects.filter(slot_id=self.slots[0][0].pk,
            status__in=Appointment.ACTIVE).count(), 1)
