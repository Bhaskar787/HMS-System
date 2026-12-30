import datetime as dt
from datetime import date
from unittest.mock import patch

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import resolve
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility, SecurityAuditEvent
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient
from apps.patients.services import register_patient
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.serializers import AppointmentSerializer, SlotSerializer
from apps.scheduling import services
from apps.scheduling.tests_helpers import activate_doctor, admin_scope, online_scope, clinical_scope
from apps.scheduling.services import (
    BookingError,
    free_slots,
    generate_slots,
    validate_schedule_scope,
    validate_slot_scope,
    weekday_of,
)


def book(patient_id, slot_id, channel="counter"):
    slot = Slot.objects.get(pk=slot_id)
    scope = online_scope(Patient.objects.get(pk=patient_id)) if channel == "online" else admin_scope(slot.facility_id)
    return services.book(patient_id, slot_id, channel=channel, scope=scope)


def _appointment_scope(pk, clinical=False, patient=False):
    appt = Appointment.objects.select_related("slot", "practitioner__staff", "patient").get(pk=pk)
    if patient:
        return online_scope(appt.patient)
    return clinical_scope(appt) if clinical else admin_scope(appt.slot.facility_id)


def cancel(pk, reason):
    return services.cancel(pk, reason, scope=_appointment_scope(pk))


def check_in(pk):
    slot = Appointment.objects.get(pk=pk).slot
    with patch("apps.scheduling.services.timezone.now", return_value=slot.start_at):
        return services.check_in(pk, scope=_appointment_scope(pk))


def start_consultation(pk):
    return services.start_consultation(pk, scope=_appointment_scope(pk, clinical=True))


def complete(pk):
    return services.complete(pk, scope=_appointment_scope(pk, clinical=True))


def confirm(pk):
    with override_settings(DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo", PORTAL_DEMO_CONFIRMATION_ENABLED=True):
        return services.confirm(pk, scope=_appointment_scope(pk, patient=True), demo=True)


@override_settings(PORTAL_FACILITY_CODE="A01", DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo", PORTAL_DEMO_CONFIRMATION_ENABLED=True)
class SchedulingRelationshipTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        sync_rbac()

    def setUp(self):
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.department = Department.objects.create(
            facility=self.facility, code="MED", name="Medicine"
        )
        self.staff = StaffProfile.objects.create(
            staff_code="DOC-1", full_name="Dr Example", facility=self.facility,
            department=self.department, designation="Doctor",
        )
        activate_doctor(self.staff)
        self.practitioner = PractitionerProfile.objects.create(
            staff=self.staff,
            council=PractitionerProfile.Council.NMC,
            registration_no="NMC-TEST-1",
        )
        self.patient = self.make_patient("Sita Example Rai", date(1990, 2, 3))
        self.day = timezone.localdate() + dt.timedelta(days=7)
        self.schedule = DoctorSchedule.objects.create(
            facility=self.facility,
            department=self.department,
            practitioner=self.practitioner,
            weekday=weekday_of(self.day),
            start_time=dt.time(9),
            end_time=dt.time(12),
            slot_minutes=10,
            valid_from=timezone.localdate(),
        )

    def make_patient(self, name, dob):
        return register_patient(
            facility=self.facility,
            data={"name": name, "sex": Patient.Sex.FEMALE, "dob": dob},
            registered_by=None,
        )

    def generate(self):
        created = generate_slots(self.day, self.day)
        self.assertIn(created, (0, 18))
        self.assertEqual(Slot.objects.count(), 18)
        return list(Slot.objects.order_by("start_at"))

    def test_relationships_reference_real_hms_records(self):
        self.assertEqual(self.schedule.facility, self.facility)
        self.assertEqual(self.schedule.department, self.department)
        self.assertEqual(self.schedule.practitioner, self.practitioner)
        slots = self.generate()
        slot = slots[0]
        self.assertEqual(slot.facility, self.facility)
        self.assertEqual(slot.department, self.department)
        self.assertEqual(slot.practitioner, self.practitioner)

        appointment = book(self.patient.pk, slot.pk)
        self.assertEqual(appointment.patient, self.patient)
        self.assertEqual(appointment.practitioner, self.practitioner)
        self.assertEqual(appointment.slot, slot)
        self.assertEqual(SlotSerializer(slot).data["practitioner_id"], self.practitioner.pk)
        appointment_data = AppointmentSerializer(appointment).data
        self.assertEqual(appointment_data["patient_id"], str(self.patient.pk))
        self.assertEqual(appointment_data["practitioner_id"], self.practitioner.pk)

    def test_schedule_slot_and_appointment_use_shared_timestamps(self):
        slot = self.generate()[0]
        appointment = Appointment.objects.create(
            patient=self.patient,
            slot=slot,
            practitioner=self.practitioner,
            appointment_date=timezone.localtime(slot.start_at).date(),
        )

        for row in (self.schedule, slot, appointment):
            with self.subTest(model=type(row).__name__):
                self.assertIsNotNone(row.created_at)
                self.assertIsNotNone(row.updated_at)
                type(row).objects.filter(pk=row.pk).update(
                    updated_at=row.updated_at - dt.timedelta(days=1)
                )
                row.refresh_from_db()
                before = row.updated_at
                row.save()
                row.refresh_from_db()
                self.assertGreater(row.updated_at, before)

    def test_department_from_another_facility_is_rejected_by_model_and_service(self):
        other_facility = Facility.objects.create(code="B02", name="Other", group_code="B02")
        other_department = Department.objects.create(
            facility=other_facility, code="MED", name="Medicine"
        )
        invalid = DoctorSchedule(
            facility=self.facility,
            department=other_department,
            practitioner=self.practitioner,
            weekday=weekday_of(self.day),
            start_time=dt.time(9),
            end_time=dt.time(10),
            valid_from=timezone.localdate(),
        )
        with self.assertRaises(ValidationError):
            invalid.full_clean()
        with self.assertRaises(ValidationError):
            invalid.save()

        # Application service validation also catches rows written via bulk or
        # direct SQL paths that bypass Model.clean()/save().
        DoctorSchedule.objects.filter(pk=self.schedule.pk).update(department=other_department)
        corrupted = DoctorSchedule.objects.get(pk=self.schedule.pk)
        with self.assertRaises(ValidationError):
            validate_schedule_scope(corrupted)
        with self.assertRaises(ValidationError):
            generate_slots(self.day, self.day)

    def _schedule(self, **overrides):
        values = {
            "facility": self.facility,
            "department": self.department,
            "practitioner": self.practitioner,
            "weekday": weekday_of(self.day),
            "start_time": dt.time(9),
            "end_time": dt.time(10),
            "valid_from": self.day,
            "valid_to": self.day,
        }
        values.update(overrides)
        return DoctorSchedule.objects.create(**values)

    def test_schedule_rejects_practitioner_from_another_facility(self):
        other_facility = Facility.objects.create(code="B02", name="Other", group_code="B02")
        other_department = Department.objects.create(
            facility=other_facility, code="MED", name="Medicine"
        )
        invalid = DoctorSchedule(
            facility=other_facility,
            department=other_department,
            practitioner=self.practitioner,
            weekday=weekday_of(self.day),
            start_time=dt.time(9),
            end_time=dt.time(10),
            valid_from=self.day,
        )
        with self.assertRaisesMessage(ValidationError, "staff facility"):
            invalid.full_clean()
        with self.assertRaisesMessage(ValidationError, "staff facility"):
            validate_schedule_scope(invalid)

    def test_schedule_allows_different_home_with_facility_doctor_assignment(self):
        other_department = Department.objects.create(
            facility=self.facility, code="SURG", name="Surgery"
        )
        invalid = DoctorSchedule(
            facility=self.facility,
            department=other_department,
            practitioner=self.practitioner,
            weekday=weekday_of(self.day),
            start_time=dt.time(9),
            end_time=dt.time(10),
            valid_from=self.day,
        )
        invalid.full_clean()
        validate_schedule_scope(invalid)

    def test_null_staff_department_allows_facility_wide_schedule(self):
        StaffProfile.objects.filter(pk=self.staff.pk).update(department=None)
        self.staff.refresh_from_db()
        self.practitioner.refresh_from_db()
        self.assertIsNone(self.staff.department_id)
        second_department = Department.objects.create(
            facility=self.facility, code="SURG", name="Surgery"
        )
        schedule = self._schedule(department=second_department)
        validate_schedule_scope(schedule)

    def test_slot_validation_allows_different_staff_home(self):
        other_department = Department.objects.create(
            facility=self.facility, code="SURG", name="Surgery"
        )
        DoctorSchedule.objects.filter(pk=self.schedule.pk).update(department=other_department)
        corrupted_schedule = DoctorSchedule.objects.get(pk=self.schedule.pk)
        slot = Slot(
            schedule=corrupted_schedule,
            facility=self.facility,
            department=other_department,
            practitioner=self.practitioner,
            start_at=timezone.now() + dt.timedelta(days=8),
            end_at=timezone.now() + dt.timedelta(days=8, minutes=10),
        )
        slot.full_clean()
        validate_slot_scope(slot)

    def test_same_facility_overlapping_schedules_are_rejected(self):
        self._schedule(start_time=dt.time(9, 30), end_time=dt.time(10, 30))
        with self.assertRaisesMessage(ValidationError, "overlap"):
            generate_slots(self.day, self.day)
        self.assertEqual(Slot.objects.count(), 0)

    def test_overlapping_schedules_across_departments_are_rejected(self):
        StaffProfile.objects.filter(pk=self.staff.pk).update(department=None)
        self.staff.refresh_from_db()
        self.practitioner.refresh_from_db()
        other_department = Department.objects.create(
            facility=self.facility, code="SURG", name="Surgery"
        )
        self._schedule(department=other_department, start_time=dt.time(9, 30), end_time=dt.time(10, 30))
        with self.assertRaisesMessage(ValidationError, "overlap"):
            generate_slots(self.day, self.day)
        self.assertEqual(Slot.objects.count(), 0)

    def test_different_slot_length_existing_slot_is_a_conflict(self):
        start = dt.datetime.combine(self.day, dt.time(9), tzinfo=timezone.get_current_timezone())
        Slot.objects.create(
            schedule=self.schedule,
            facility=self.facility,
            department=self.department,
            practitioner=self.practitioner,
            start_at=start,
            end_at=start + dt.timedelta(minutes=15),
        )
        with self.assertRaisesMessage(ValidationError, "Slot generation conflict"):
            generate_slots(self.day, self.day)
        self.assertEqual(Slot.objects.count(), 1)

    def test_existing_slot_attached_to_another_schedule_is_a_conflict(self):
        other_schedule = self._schedule(start_time=dt.time(14), end_time=dt.time(15))
        start = dt.datetime.combine(self.day, dt.time(9), tzinfo=timezone.get_current_timezone())
        Slot.objects.create(
            schedule=other_schedule,
            facility=self.facility,
            department=self.department,
            practitioner=self.practitioner,
            start_at=start,
            end_at=start + dt.timedelta(minutes=10),
        )
        with self.assertRaisesMessage(ValidationError, "Slot generation conflict"):
            generate_slots(self.day, self.day)
        self.assertEqual(Slot.objects.count(), 1)

    def test_conflict_partway_through_generation_rolls_back_new_slots(self):
        other_schedule = self._schedule(start_time=dt.time(14), end_time=dt.time(15))
        conflict_start = dt.datetime.combine(
            self.day, dt.time(9, 20), tzinfo=timezone.get_current_timezone()
        )
        Slot.objects.create(
            schedule=other_schedule,
            facility=self.facility,
            department=self.department,
            practitioner=self.practitioner,
            start_at=conflict_start,
            end_at=conflict_start + dt.timedelta(minutes=10),
        )
        with self.assertRaisesMessage(ValidationError, "Slot generation conflict"):
            generate_slots(self.day, self.day)
        self.assertEqual(Slot.objects.count(), 1)
        self.assertTrue(Slot.objects.filter(schedule=other_schedule).exists())

    def test_adjacent_schedules_are_allowed(self):
        self._schedule(start_time=dt.time(12), end_time=dt.time(13))
        self.assertEqual(generate_slots(self.day, self.day), 24)
        self.assertEqual(Slot.objects.count(), 24)

    def test_generation_only_rejects_overlap_during_shared_effective_weekday(self):
        self._schedule(
            start_time=dt.time(9, 30),
            end_time=dt.time(10, 30),
            valid_from=self.day + dt.timedelta(days=7),
            valid_to=self.day + dt.timedelta(days=7),
        )
        self.assertEqual(generate_slots(self.day, self.day), 18)

    def test_slot_scope_is_checked_by_model_and_booking_service(self):
        slot = self.generate()[0]
        other_facility = Facility.objects.create(code="B02", name="Other", group_code="B02")
        invalid = Slot(
            schedule=self.schedule,
            facility=other_facility,
            department=self.department,
            practitioner=self.practitioner,
            start_at=slot.start_at + dt.timedelta(hours=1),
            end_at=slot.end_at + dt.timedelta(hours=1),
        )
        with self.assertRaises(ValidationError):
            invalid.full_clean()

        Slot.objects.filter(pk=slot.pk).update(facility=other_facility)
        corrupted = Slot.objects.select_related("schedule", "department").get(pk=slot.pk)
        with self.assertRaises(ValidationError):
            validate_slot_scope(corrupted)
        with self.assertRaises(BookingError):
            book(self.patient.pk, slot.pk)

    def test_foreign_keys_are_enforced_by_the_database(self):
        invalid = DoctorSchedule(
            facility_id=999999,
            department=self.department,
            practitioner=self.practitioner,
            weekday=weekday_of(self.day),
            start_time=dt.time(9),
            end_time=dt.time(10),
            valid_from=timezone.localdate(),
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                DoctorSchedule.objects.bulk_create([invalid])
                with connection.cursor() as cursor:
                    cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")

    def test_generator_preserves_existing_slot_generation_and_is_idempotent(self):
        self.assertEqual(generate_slots(self.day, self.day), 18)
        self.assertEqual(generate_slots(self.day, self.day), 0)
        self.assertEqual(Slot.objects.count(), 18)

    def test_booking_conflict_and_patient_doctor_day_conflict(self):
        slots = self.generate()
        appointment = book(self.patient.pk, slots[0].pk)
        self.assertEqual(appointment.status, Appointment.Status.BOOKED)
        with self.assertRaisesRegex(BookingError, "already booked"):
            book(self.make_patient("Ram Example Rai", date(1988, 4, 5)).pk, slots[0].pk)
        with self.assertRaisesRegex(BookingError, "already has an appointment"):
            book(self.patient.pk, slots[1].pk)
        self.assertEqual(free_slots(self.practitioner.pk, self.day).count(), 17)

    def test_rescheduling_revalidates_patient_facility(self):
        other_facility = Facility.objects.create(code="B02", name="Other", group_code="B02")
        foreign_patient = register_patient(
            facility=other_facility,
            data={"name": "Foreign Existing", "sex": Patient.Sex.FEMALE, "dob": date(1992, 3, 4)},
            registered_by=None,
        )
        slot = self.generate()[0]
        appointment = Appointment.objects.create(
            patient=foreign_patient, slot=slot, practitioner=self.practitioner, appointment_date=self.day,
        )
        with self.assertRaisesRegex(BookingError, "Patient not found"):
            services.reschedule(appointment.pk, self.generate()[1].pk, scope=admin_scope(self.facility.pk))
        appointment.refresh_from_db()
        self.assertEqual(appointment.status, Appointment.Status.BOOKED)

    def test_online_hold_confirm_and_expiry_behavior(self):
        slot = self.generate()[0]
        held = book(self.patient.pk, slot.pk, channel=Appointment.Channel.ONLINE)
        self.assertEqual(held.status, Appointment.Status.HELD)
        self.assertIsNotNone(held.hold_expires_at)
        self.assertEqual(free_slots(self.practitioner.pk, self.day).count(), 17)
        confirmed = confirm(held.pk)
        self.assertEqual(confirmed.status, Appointment.Status.BOOKED)

        second_patient = self.make_patient("Ram Example Rai", date(1988, 4, 5))
        other_slot = self.generate()[1]
        expired = book(second_patient.pk, other_slot.pk, channel=Appointment.Channel.ONLINE)
        Appointment.objects.filter(pk=expired.pk).update(
            hold_expires_at=timezone.now() - dt.timedelta(seconds=1)
        )
        with self.assertRaisesRegex(BookingError, "hold has expired"):
            confirm(expired.pk)
        expired.refresh_from_db()
        self.assertEqual(expired.status, Appointment.Status.EXPIRED)

    def test_cancel_check_in_and_completion_transitions(self):
        slot = self.generate()[0]
        appointment = book(self.patient.pk, slot.pk)
        cancelled = cancel(appointment.pk, "Patient called")
        self.assertEqual(cancelled.status, Appointment.Status.CANCELLED)
        self.assertEqual(cancelled.cancel_reason, "Patient called")

        next_patient = self.make_patient("Ram Example Rai", date(1988, 4, 5))
        next_slot = self.generate()[1]
        appointment = book(next_patient.pk, next_slot.pk)
        checked_in = check_in(appointment.pk)
        self.assertEqual(checked_in.status, Appointment.Status.CHECKED_IN)
        self.assertIsNotNone(checked_in.checked_in_at)
        self.assertEqual(start_consultation(appointment.pk).status, Appointment.Status.IN_CONSULTATION)
        self.assertEqual(complete(appointment.pk).status, Appointment.Status.COMPLETED)

    def test_nonexistent_patient_is_rejected(self):
        slot = self.generate()[0]
        with self.assertRaisesRegex(BookingError, "Patient not found"):
            book(999999, slot.pk)

    def test_scheduling_routes_are_registered(self):
        # Routes are switched on now that the views use UUID patients and ForeignKeys
        # and are covered by AppointmentApiTests below.
        resolve("/api/v1/scheduling/appointments/")
        resolve("/api/v1/scheduling/slots/free/")


# ---------------------------------------------------------------------------
# API tests (AJ): permissions, in-consultation, no-show, reschedule
# ---------------------------------------------------------------------------

def make_staff(username, role, facility):
    """A user with one role at the facility (same set-up as the patients tests)."""
    user = get_user_model().objects.create_user(username=username, password="x")
    StaffProfile.objects.create(staff_code=username.upper(), full_name=username, user=user, facility=facility)
    RoleAssignment.objects.create(
        user=user, group=Group.objects.get(name=role), facility=facility, valid_from=timezone.localdate(),
    )
    return user


@override_settings(PORTAL_FACILITY_CODE="A01", DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo", PORTAL_DEMO_CONFIRMATION_ENABLED=True)
class AppointmentApiTests(TestCase):
    def setUp(self):
        sync_rbac()                                                      # roles and permissions
        self.facility = Facility.objects.create(code="A01", name="Main Hospital", group_code="A01")
        department = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        doctor_staff = StaffProfile.objects.create(
            staff_code="DOC-1", full_name="Dr Example", facility=self.facility,
            department=department, designation="Doctor",
        )
        activate_doctor(doctor_staff)
        self.practitioner = PractitionerProfile.objects.create(
            staff=doctor_staff, council=PractitionerProfile.Council.NMC, registration_no="NMC-API-1",
        )
        self.day = timezone.localdate() + dt.timedelta(days=7)          # a date safely in the future
        DoctorSchedule.objects.create(
            facility=self.facility, department=department, practitioner=self.practitioner,
            weekday=weekday_of(self.day), start_time=dt.time(9), end_time=dt.time(12),
            slot_minutes=10, valid_from=timezone.localdate(),
        )
        generate_slots(self.day, self.day)                               # 18 slots
        self.slots = list(Slot.objects.order_by("start_at"))
        self.p1 = self.make_patient("Sita Example Rai", date(1990, 2, 3))
        self.p2 = self.make_patient("Ram Example Rai", date(1988, 4, 5))
        self.front_office = make_staff("front", "Front office", self.facility)   # may book
        self.doctor = doctor_staff.user
        self.pharmacist = make_staff("pharma", "Pharmacist", self.facility)       # no access
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.client.force_authenticate(self.front_office)                # skip the login step in tests

    def make_patient(self, name, dob):
        patient = register_patient(
            facility=self.facility, data={"name": name, "sex": Patient.Sex.FEMALE, "dob": dob}, registered_by=None,
        )
        return str(patient.pk)                                           # the API sends UUIDs as text

    def url(self, appt_id, action=""):
        base = f"/api/v1/scheduling/appointments/{appt_id}/"
        return f"{base}{action}/" if action else base

    def free(self):
        return self.client.get(
            "/api/v1/scheduling/slots/free/", {"practitioner_id": self.practitioner.pk, "date": self.day},
        )

    def book(self, patient_id, slot, channel="counter"):
        return self.client.post(
            "/api/v1/scheduling/appointments/",
            {"patient_id": patient_id, "slot_id": slot.id, "channel": channel}, format="json",
        )

    # --- basics ---

    def test_staff_slot_range_is_bounded_and_respects_facility(self):
        url = "/api/v1/scheduling/slots/free-range/"
        query = {"practitioner_id": self.practitioner.pk, "date_from": self.day, "days": 14}
        response = self.client.get(url, query)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), len(self.slots))
        self.book(self.p1, self.slots[0])
        self.assertEqual(len(self.client.get(url, query).json()), len(self.slots) - 1)
        self.assertEqual(self.client.get(url, {**query, "days": 32}).status_code, 400)
        self.client.force_authenticate(self.pharmacist)
        self.assertEqual(self.client.get(url, query).status_code, 403)

    def test_recent_bookings_first_and_clinical_actions_are_scoped(self):
        first = self.book(self.p1, self.slots[0]).json()
        second = self.book(self.p2, self.slots[1]).json()
        rows = self.client.get("/api/v1/scheduling/appointments/").json()["results"]
        self.assertEqual([row["id"] for row in rows], [second["id"], first["id"]])
        self.assertFalse(rows[0]["can_treat"])
        self.client.force_authenticate(self.doctor)
        rows = self.client.get("/api/v1/scheduling/appointments/").json()["results"]
        self.assertTrue(all(row["can_treat"] for row in rows))
        self.assertEqual(len(rows), 2)

    def test_login_required(self):
        self.assertIn(APIClient().get("/api/v1/scheduling/appointments/").status_code, (401, 403))

    def test_free_slots_lists_18(self):
        response = self.free()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 18)
        self.assertEqual(response.json()[0]["practitioner_name"], "Dr Example")
        self.assertEqual(response.json()[0]["department_name"], "Medicine")

    def test_practitioner_lookup_is_facility_scoped_and_searchable(self):
        response = self.client.get("/api/v1/scheduling/practitioners/", {"q": "example"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
        self.assertEqual(response.json()[0]["name"], "Dr Example")
        self.assertNotIn("registration_no", response.json()[0])

        self.make_other_facility_schedule()
        response = self.client.get("/api/v1/scheduling/practitioners/")
        self.assertEqual([row["name"] for row in response.json()], ["Dr Example"])

    def test_scheduling_department_lookup_only_returns_departments_with_schedules(self):
        response = self.client.get("/api/v1/scheduling/departments/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [{"id": self.practitioner.staff.department_id, "code": "MED", "name": "Medicine", "practitioner_count": 1}])

    def test_practitioner_lookup_requires_appointment_read_permission(self):
        self.client.force_authenticate(self.pharmacist)
        self.assertEqual(self.client.get("/api/v1/scheduling/practitioners/").status_code, 403)
        self.assertEqual(self.client.get("/api/v1/scheduling/departments/").status_code, 403)

    def make_other_facility_schedule(self):
        other = Facility.objects.create(code="B02", name="Other Hospital", group_code="B02")
        department = Department.objects.create(facility=other, code="MED", name="Medicine")
        staff = StaffProfile.objects.create(
            staff_code="DOC-OTHER", full_name="Dr Other", facility=other, department=department,
        )
        activate_doctor(staff)
        practitioner = PractitionerProfile.objects.create(
            staff=staff, council=PractitionerProfile.Council.NMC, registration_no="NMC-OTHER",
        )
        schedule = DoctorSchedule.objects.create(
            facility=other, department=department, practitioner=practitioner,
            weekday=weekday_of(self.day), start_time=dt.time(13), end_time=dt.time(14),
            slot_minutes=10, valid_from=timezone.localdate(),
        )
        generate_slots(self.day, self.day)
        return other, practitioner, list(Slot.objects.filter(schedule=schedule).order_by("start_at"))

    def test_free_slots_are_scoped_to_selected_facility(self):
        other, practitioner, _ = self.make_other_facility_schedule()
        response = self.client.get(
            "/api/v1/scheduling/slots/free/",
            {"practitioner_id": practitioner.pk, "date": self.day},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_booking_foreign_facility_slot_is_refused(self):
        _, _, foreign_slots = self.make_other_facility_schedule()
        response = self.book(self.p1, foreign_slots[0])
        self.assertEqual(response.status_code, 403)

    def test_appointment_list_and_detail_are_scoped_to_selected_facility(self):
        _, _, foreign_slots = self.make_other_facility_schedule()
        foreign = Appointment.objects.create(
            patient=Patient.objects.get(pk=self.p1), slot=foreign_slots[0],
            practitioner=foreign_slots[0].practitioner, appointment_date=self.day,
        )
        listed = self.client.get("/api/v1/scheduling/appointments/")
        detailed = self.client.get(self.url(foreign.pk))
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["results"], [])
        self.assertEqual(detailed.status_code, 404)

    def test_reschedule_cannot_move_appointment_to_another_facility(self):
        appt = self.book(self.p1, self.slots[0]).json()
        _, _, foreign_slots = self.make_other_facility_schedule()
        response = self.reschedule(appt["id"], foreign_slots[0])
        self.assertEqual(response.status_code, 403)
        self.assertEqual(Appointment.objects.get(pk=appt["id"]).status, "booked")

    def test_book_then_slot_disappears_from_free_list(self):
        response = self.book(self.p1, self.slots[0])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "booked")
        self.assertEqual(response.json()["patient_id"], self.p1)
        self.assertEqual(response.json()["patient_name"], "Sita Example Rai")
        self.assertEqual(response.json()["practitioner_name"], "Dr Example")
        self.assertEqual(response.json()["department_name"], "Medicine")
        self.assertEqual(len(self.free().json()), 17)
        event = SecurityAuditEvent.objects.filter(action="appointment.booked").latest("id")
        self.assertEqual(event.resource_id, str(response.json()["id"]))
        self.assertEqual((event.metadata["from"], event.metadata["to"]), (None, "booked"))
        self.assertEqual(event.metadata["department_id"], self.slots[0].department_id)

    def test_double_booking_returns_409(self):
        self.book(self.p1, self.slots[0])
        response = self.book(self.p2, self.slots[0])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "This slot is already booked.")

    def test_unknown_patient_returns_409(self):
        response = self.book("00000000-0000-0000-0000-000000000000", self.slots[0])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Patient not found.")

    def test_restricted_patient_cannot_be_booked_by_uuid(self):
        restricted = register_patient(
            facility=self.facility,
            data={"name": "Restricted Example", "sex": Patient.Sex.FEMALE, "dob": date(1990, 2, 3)},
            registered_by=None,
        )
        Patient.objects.filter(pk=restricted.pk).update(is_restricted=True)
        response = self.book(str(restricted.pk), self.slots[0])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Patient not found.")

    def test_foreign_facility_patient_cannot_be_booked_by_uuid(self):
        other = Facility.objects.create(code="B02", name="Other", group_code="B02")
        patient = register_patient(
            facility=other,
            data={"name": "Foreign Patient", "sex": Patient.Sex.FEMALE, "dob": date(1990, 2, 3)},
            registered_by=None,
        )
        response = self.book(str(patient.pk), self.slots[0])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Patient not found.")

    def test_merged_patient_cannot_be_booked_by_uuid(self):
        patient = Patient.objects.get(pk=self.p1)
        Patient.objects.filter(pk=patient.pk).update(status=Patient.Status.MERGED, merged_into=Patient.objects.get(pk=self.p2))
        response = self.book(self.p1, self.slots[0])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Patient not found.")

    def test_existing_restricted_patient_appointments_are_hidden(self):
        restricted = register_patient(
            facility=self.facility,
            data={"name": "Restricted Example", "sex": Patient.Sex.FEMALE, "dob": date(1990, 2, 3)},
            registered_by=None,
        )
        Patient.objects.filter(pk=restricted.pk).update(is_restricted=True)
        appt = Appointment.objects.create(
            patient=restricted,
            slot=self.slots[0],
            practitioner=self.practitioner,
            appointment_date=self.day,
            status=Appointment.Status.BOOKED,
        )
        self.assertEqual(self.client.get("/api/v1/scheduling/appointments/").json()["results"], [])
        self.assertEqual(self.client.get(self.url(appt.pk)).status_code, 404)

    def test_bad_input_returns_400(self):
        response = self.client.post(
            "/api/v1/scheduling/appointments/", {"patient_id": "not-a-uuid", "slot_id": "abc"}, format="json",
        )
        self.assertEqual(response.status_code, 400)

    def check_in_at_slot(self, pk):
        slot = Appointment.objects.get(pk=pk).slot
        with patch("apps.scheduling.services.timezone.now", return_value=slot.start_at):
            return self.client.post(self.url(pk, "check-in"))

    def test_cancel_check_in_consult_complete(self):
        appt = self.book(self.p1, self.slots[0]).json()
        cancel = self.client.post(self.url(appt["id"], "cancel"), {"reason": "Patient called"}, format="json")
        self.assertEqual(cancel.json()["status"], "cancelled")
        appt2 = self.book(self.p2, self.slots[0]).json()                 # slot is free again
        self.assertEqual(self.check_in_at_slot(appt2["id"]).json()["status"], "checked_in")
        self.client.force_authenticate(self.doctor)                      # the doctor takes over
        self.assertEqual(
            self.client.post(self.url(appt2["id"], "start-consultation")).json()["status"], "in_consultation",
        )
        self.assertEqual(self.client.post(self.url(appt2["id"], "complete")).json()["status"], "completed")

    def test_doctor_cannot_view_or_consult_another_practitioners_appointment(self):
        other_staff = StaffProfile.objects.create(
            staff_code="DOC-2", full_name="Dr Other", facility=self.facility,
            department=self.practitioner.staff.department, designation="Doctor",
        )
        activate_doctor(other_staff)
        other_practitioner = PractitionerProfile.objects.create(
            staff=other_staff, council=PractitionerProfile.Council.NMC, registration_no="NMC-API-2",
        )
        DoctorSchedule.objects.create(
            facility=self.facility, department=other_staff.department, practitioner=other_practitioner,
            weekday=weekday_of(self.day), start_time=dt.time(13), end_time=dt.time(14),
            slot_minutes=10, valid_from=timezone.localdate(),
        )
        generate_slots(self.day, self.day)
        other_slot = Slot.objects.filter(practitioner=other_practitioner).order_by("start_at").first()
        other_appointment = services.book(self.p2, other_slot.pk, scope=admin_scope(self.facility.pk))
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.client.get("/api/v1/scheduling/appointments/").json()["results"], [])
        self.assertEqual(self.client.get(self.url(other_appointment.pk)).status_code, 404)
        self.assertEqual(self.client.post(self.url(other_appointment.pk, "start-consultation")).status_code, 404)

    def online_hold(self, patient_id, slot):
        return services.book(patient_id, slot.pk, channel="online",
                             scope=online_scope(Patient.objects.get(pk=patient_id)))

    def test_staff_cannot_confirm_online_hold(self):
        held = self.online_hold(self.p1, self.slots[0])
        self.assertEqual(held.status, "held")
        self.assertEqual(len(self.free().json()), 17)
        response = self.client.post(self.url(held.pk, "confirm"))
        self.assertEqual(response.status_code, 403)
        held.refresh_from_db()
        self.assertEqual(held.status, "held")

    def test_expired_hold_frees_slot_and_confirm_fails(self):
        held = self.online_hold(self.p1, self.slots[0])
        Appointment.objects.filter(pk=held.pk).update(hold_expires_at=timezone.now() - dt.timedelta(seconds=1))
        self.assertEqual(len(self.free().json()), 18)
        with self.assertRaises(BookingError):
            confirm(held.pk)
        held.refresh_from_db()
        self.assertEqual(held.status, "expired")

    def test_unknown_appointment_returns_404(self):
        self.assertEqual(self.client.post(self.url(99999, "check-in")).status_code, 404)

    def test_list_filtered_by_patient(self):
        self.book(self.p1, self.slots[0])
        self.book(self.p2, self.slots[1])
        response = self.client.get("/api/v1/scheduling/appointments/", {"patient_id": self.p1})
        self.assertEqual(len(response.json()["results"]), 1)

    def test_list_in_time_order_starts_with_the_earliest_visit(self):
        self.book(self.p1, self.slots[3])
        self.book(self.p2, self.slots[1])
        url = "/api/v1/scheduling/appointments/"
        slots = lambda **query: [row["slot"] for row in self.client.get(url, query).json()["results"]]  # noqa: E731
        earlier, later = self.slots[1].pk, self.slots[3].pk
        self.assertEqual(slots(order="time"), [earlier, later])
        self.assertEqual(self.client.get(url, {"order": "random"}).status_code, 400)

    def test_list_can_leave_out_cancelled_visits(self):
        kept = self.book(self.p1, self.slots[0]).json()["id"]
        gone = self.book(self.p2, self.slots[1]).json()["id"]
        Appointment.objects.filter(pk=gone).update(status="cancelled", cancelled_at=timezone.now(), cancel_reason="test")
        ids = lambda **query: {row["id"] for row in self.client.get(  # noqa: E731
            "/api/v1/scheduling/appointments/", query).json()["results"]}
        self.assertEqual(ids(), {kept, gone})
        self.assertEqual(ids(hide_cancelled="true"), {kept})
        self.assertEqual(ids(hide_cancelled="true", status="cancelled"), {gone})    # asked for by name

    def test_list_with_bad_patient_id_is_empty_not_error(self):
        self.book(self.p1, self.slots[0])
        response = self.client.get("/api/v1/scheduling/appointments/", {"patient_id": "123"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["results"], [])

    def test_list_rejects_invalid_filter_values(self):
        for filters, field in (({"date": "undefined"}, "date"),
                               ({"practitioner_id": "undefined"}, "practitioner_id"),
                               ({"status": "undefined"}, "status")):
            with self.subTest(filters=filters):
                response = self.client.get("/api/v1/scheduling/appointments/", filters)
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json())

    def test_search_patient_then_book_with_returned_id(self):
        # search the patient first, then book with the id the search gives.
        found = self.client.get("/api/v1/patients/search/", {"q": "sita"})
        self.assertEqual(found.status_code, 200)
        patient_id = found.json()["results"][0]["id"]
        self.assertEqual(patient_id, self.p1)
        self.assertEqual(self.book(patient_id, self.slots[0]).status_code, 201)

    # --- permissions ---

    def test_doctor_can_view_free_slots_but_not_book(self):
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.free().status_code, 200)
        self.assertEqual(self.book(self.p1, self.slots[0]).status_code, 403)

    def test_pharmacist_cannot_see_appointments(self):
        self.client.force_authenticate(self.pharmacist)
        self.assertEqual(self.free().status_code, 403)

    # --- no-show ---

    def move_slot_to_past(self, slot, minutes_ago):
        """We can't book a past slot, so book first, then pretend time has passed."""
        start = timezone.now() - dt.timedelta(minutes=minutes_ago)
        Slot.objects.filter(pk=slot.pk).update(start_at=start, end_at=start + dt.timedelta(minutes=10))
        # The model checks that an appointment's date matches its slot's date, so move both.
        Appointment.objects.filter(slot=slot).update(appointment_date=timezone.localtime(start).date(),
            session_ends_at=timezone.now() - dt.timedelta(minutes=minutes_ago))

    def test_no_show_after_grace_period(self):
        appt = self.book(self.p1, self.slots[0]).json()
        self.move_slot_to_past(self.slots[0], minutes_ago=45)
        response = self.client.post(self.url(appt["id"], "no-show"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "no_show")

    def test_no_show_too_early_is_refused(self):
        appt = self.book(self.p1, self.slots[0]).json()
        self.move_slot_to_past(self.slots[0], minutes_ago=10)           # only 10 minutes late
        self.assertEqual(self.client.post(self.url(appt["id"], "no-show")).status_code, 409)

    def test_checked_in_patient_cannot_be_no_show(self):
        appt = self.book(self.p1, self.slots[0]).json()
        self.check_in_at_slot(appt["id"])
        self.move_slot_to_past(self.slots[0], minutes_ago=45)
        self.assertEqual(self.client.post(self.url(appt["id"], "no-show")).status_code, 409)

    def test_doctor_cannot_mark_no_show(self):
        appt = self.book(self.p1, self.slots[0]).json()
        self.move_slot_to_past(self.slots[0], minutes_ago=45)
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.client.post(self.url(appt["id"], "no-show")).status_code, 403)

    def test_nightly_job_marks_only_late_bookings(self):
        late = self.book(self.p1, self.slots[0]).json()
        future = self.book(self.p2, self.slots[1]).json()
        self.move_slot_to_past(self.slots[0], minutes_ago=45)
        call_command("mark_no_shows", verbosity=0)
        self.assertEqual(Appointment.objects.get(pk=late["id"]).status, "no_show")
        self.assertEqual(Appointment.objects.get(pk=future["id"]).status, "booked")

    # --- in consultation ---

    def checked_in(self):
        appt = self.book(self.p1, self.slots[0]).json()
        self.check_in_at_slot(appt["id"])
        return appt["id"]

    def test_front_office_cannot_start_consultation(self):
        appt_id = self.checked_in()                                      # still front office
        self.assertEqual(self.client.post(self.url(appt_id, "start-consultation")).status_code, 403)

    def test_must_check_in_before_consultation(self):
        appt = self.book(self.p1, self.slots[0]).json()
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.client.post(self.url(appt["id"], "start-consultation")).status_code, 409)

    def test_cannot_complete_without_consultation(self):
        appt_id = self.checked_in()
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.client.post(self.url(appt_id, "complete")).status_code, 409)

    def test_in_consultation_still_occupies_the_slot(self):
        appt_id = self.checked_in()
        self.client.force_authenticate(self.doctor)
        self.client.post(self.url(appt_id, "start-consultation"))
        self.client.force_authenticate(self.front_office)
        self.assertEqual(self.book(self.p2, self.slots[0]).status_code, 409)
        self.assertEqual(len(self.free().json()), 17)

    # --- reschedule ---

    def reschedule(self, appt_id, slot):
        return self.client.post(self.url(appt_id, "reschedule"), {"slot_id": slot.id}, format="json")

    def test_reschedule_moves_to_new_slot(self):
        old = self.book(self.p1, self.slots[0]).json()
        response = self.reschedule(old["id"], self.slots[5])
        self.assertEqual(response.status_code, 200)
        new = response.json()
        self.assertEqual(new["slot"], self.slots[5].id)
        self.assertEqual(new["status"], "booked")
        self.assertEqual(new["rescheduled_from"], old["id"])
        self.assertEqual(Appointment.objects.get(pk=old["id"]).status, "rescheduled")
        free_ids = [s["id"] for s in self.free().json()]
        self.assertIn(self.slots[0].id, free_ids)                        # old slot is free again
        self.assertNotIn(self.slots[5].id, free_ids)                     # new slot is taken

    def test_reschedule_same_doctor_same_day_is_allowed(self):
        old = self.book(self.p1, self.slots[0]).json()                   # one-per-day rule must not block it
        self.assertEqual(self.reschedule(old["id"], self.slots[1]).status_code, 200)

    def test_reschedule_to_taken_slot_changes_nothing(self):
        mine = self.book(self.p1, self.slots[0]).json()
        self.book(self.p2, self.slots[1])                                # someone else has slot 1
        self.assertEqual(self.reschedule(mine["id"], self.slots[1]).status_code, 409)
        self.assertEqual(Appointment.objects.get(pk=mine["id"]).status, "booked")   # rolled back

    def test_cannot_reschedule_after_check_in(self):
        appt = self.book(self.p1, self.slots[0]).json()
        self.check_in_at_slot(appt["id"])
        self.assertEqual(self.reschedule(appt["id"], self.slots[1]).status_code, 409)

    def test_paid_online_booking_stays_booked_after_reschedule(self):
        held = self.online_hold(self.p1, self.slots[0])
        confirm(held.pk)
        new = self.reschedule(held.pk, self.slots[2]).json()
        self.assertEqual(new["status"], "booked")
        self.assertIsNone(new["hold_expires_at"])

    def test_doctor_cannot_reschedule(self):
        appt = self.book(self.p1, self.slots[0]).json()
        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.reschedule(appt["id"], self.slots[1]).status_code, 403)


    # --- patient status ---

    def test_deceased_patient_cannot_be_booked(self):
        Patient.objects.filter(pk=self.p1).update(status=Patient.Status.DECEASED)
        response = self.book(self.p1, self.slots[0])
        self.assertEqual(response.status_code, 409)
        self.assertIn("deceased", response.json()["detail"])

    def test_merged_record_cannot_be_booked(self):
        Patient.objects.filter(pk=self.p1).update(status=Patient.Status.MERGED, merged_into_id=self.p2)
        response = self.book(self.p1, self.slots[0])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "Patient not found.")

