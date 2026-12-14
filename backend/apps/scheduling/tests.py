import datetime as dt
from datetime import date

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.test import TestCase
from django.urls import Resolver404, resolve
from django.utils import timezone

from apps.core.models import Department, Facility
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.patients.models import Patient
from apps.patients.services import register_patient
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.serializers import AppointmentSerializer, SlotSerializer
from apps.scheduling.services import (
    BookingError,
    book,
    cancel,
    check_in,
    complete,
    confirm,
    free_slots,
    generate_slots,
    validate_schedule_scope,
    validate_slot_scope,
    weekday_of,
)


class SchedulingRelationshipTests(TestCase):
    def setUp(self):
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.department = Department.objects.create(
            facility=self.facility, code="MED", name="Medicine"
        )
        self.staff = StaffProfile.objects.create(
            staff_code="DOC-1", full_name="Dr Example", facility=self.facility,
            department=self.department, designation="Doctor",
        )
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

    def test_schedule_rejects_practitioner_from_another_department(self):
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
        with self.assertRaisesMessage(ValidationError, "staff department"):
            invalid.full_clean()
        with self.assertRaisesMessage(ValidationError, "staff department"):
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

    def test_slot_validation_rejects_practitioner_department_mismatch(self):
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
        with self.assertRaisesMessage(ValidationError, "staff department"):
            slot.full_clean()
        with self.assertRaisesMessage(ValidationError, "staff department"):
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
        self.assertEqual(complete(appointment.pk).status, Appointment.Status.COMPLETED)

    def test_nonexistent_patient_is_rejected(self):
        slot = self.generate()[0]
        with self.assertRaisesRegex(BookingError, "Patient not found"):
            book(999999, slot.pk)

    def test_production_scheduling_routes_remain_unregistered(self):
        with self.assertRaises(Resolver404):
            resolve("/api/v1/scheduling/appointments/")
        with self.assertRaises(Resolver404):
            resolve("/api/v1/scheduling/slots/free/")
