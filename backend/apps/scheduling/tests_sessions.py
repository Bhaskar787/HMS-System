"""Step 1 of walk-in tickets: appointment and walk-in sessions."""

import datetime as dt

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac
from apps.scheduling.models import DoctorSchedule, Slot
from apps.scheduling.selectors import bookable_doctors
from apps.scheduling.services import generate_slots, weekday_of

WALK_IN = DoctorSchedule.SessionType.WALK_IN
APPOINTMENT = DoctorSchedule.SessionType.APPOINTMENT


class SessionTypeTests(TestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main Hospital", group_code="A01")
        self.opd = Department.objects.create(facility=self.facility, code="MED", name="General Medicine")
        self.user = get_user_model().objects.create_user(username="dr.sunita")
        staff = StaffProfile.objects.create(
            staff_code="DOC-1", full_name="Dr Sunita Sharma", facility=self.facility,
            department=self.opd, designation="Doctor", user=self.user,
        )
        RoleAssignment.objects.create(user=self.user, group=Group.objects.get(name="Doctor"),
                                      facility=self.facility, valid_from=timezone.localdate())
        self.doctor = PractitionerProfile.objects.create(
            staff=staff, council=PractitionerProfile.Council.NMC, registration_no="NMC-S-1",
        )
        self.day = timezone.localdate() + dt.timedelta(days=7)

    def session(self, start, end, kind=APPOINTMENT, minutes=15, cutoff=30, **extra):
        return DoctorSchedule.objects.create(
            facility=self.facility, department=self.opd, practitioner=self.doctor,
            weekday=weekday_of(self.day), start_time=dt.time(*start), end_time=dt.time(*end),
            slot_minutes=minutes, valid_from=timezone.localdate(), session_type=kind,
            walk_in_cutoff_minutes=cutoff, **extra,
        )

    # --- capacity ---

    def test_walk_in_capacity_is_length_minus_cutoff_over_minutes(self):
        walk_in = self.session((11, 0), (13, 0), WALK_IN, minutes=15, cutoff=30)
        self.assertEqual(walk_in.session_minutes, 120)
        self.assertEqual(walk_in.walk_in_capacity, 6)                     # (120 - 30) / 15

    def test_appointment_session_has_no_walk_in_capacity(self):
        self.assertEqual(self.session((9, 0), (11, 0)).walk_in_capacity, 0)

    def test_walk_in_session_must_fit_at_least_one_ticket(self):
        with self.assertRaises(ValidationError):
            self.session((11, 0), (11, 30), WALK_IN, minutes=15, cutoff=20)   # (30 - 20) < 15

    def test_new_sessions_default_to_appointment(self):
        schedule = DoctorSchedule.objects.create(
            facility=self.facility, department=self.opd, practitioner=self.doctor,
            weekday=weekday_of(self.day), start_time=dt.time(9), end_time=dt.time(10),
            valid_from=timezone.localdate(),
        )
        self.assertEqual(schedule.session_type, APPOINTMENT)

    # --- slots ---

    def test_only_appointment_sessions_create_slots(self):
        self.session((9, 0), (11, 0), minutes=15)                         # 8 slots
        self.session((11, 0), (13, 0), WALK_IN)                           # tokens, no slots
        generate_slots(self.day, self.day)
        self.assertEqual(Slot.objects.count(), 8)
        self.assertTrue(all(s.end_at <= timezone.make_aware(dt.datetime.combine(self.day, dt.time(11)))
                            for s in Slot.objects.all()))

    def test_appointment_and_walk_in_sessions_cannot_overlap(self):
        self.session((9, 0), (12, 0))
        self.session((11, 0), (13, 0), WALK_IN)                           # overlaps 11:00 to 12:00
        with self.assertRaisesMessage(ValidationError, "overlap"):
            generate_slots(self.day, self.day)

    def test_back_to_back_sessions_are_allowed(self):
        self.session((9, 0), (11, 0))
        self.session((11, 0), (13, 0), WALK_IN)
        generate_slots(self.day, self.day)                                # no error

    # --- who appears online ---

    def test_walk_in_only_doctor_is_not_bookable_online(self):
        self.session((11, 0), (13, 0), WALK_IN)
        generate_slots(self.day, self.day)
        self.assertFalse(bookable_doctors().exists())          # walk-in sessions make no slots
        self.session((9, 0), (11, 0))
        generate_slots(self.day, self.day)
        self.assertTrue(bookable_doctors().exists())

    # --- doctor setup API ---

    def admin_client(self):
        admin = get_user_model().objects.create_superuser(username="admin", password="x", email="a@example.com")
        from django.contrib.auth.models import Group
        from apps.identity.models import RoleAssignment, StaffProfile
        StaffProfile.objects.create(user=admin, staff_code="ADMIN", full_name="Admin", facility=self.facility)
        RoleAssignment.objects.create(user=admin, group=Group.objects.get(name="Hospital administrator"),
                                      facility=self.facility, valid_from=timezone.localdate())
        client = APIClient()
        client.force_authenticate(admin)
        client.credentials(HTTP_X_FACILITY_CODE="A01")
        return client

    def post_schedule(self, client, **body):
        payload = {
            "staff_code": "DOC-1", "department_code": "MED", "weekday": weekday_of(self.day),
            "start_time": "11:00", "end_time": "13:00", "slot_minutes": 15,
        }
        payload.update(body)
        return client.post("/api/v1/clinical-setup/schedules/", payload, format="json")

    def test_api_creates_walk_in_session_without_slots(self):
        response = self.post_schedule(self.admin_client(), session_type="walk_in", room="Room 3",
                                      walk_in_cutoff_minutes=30)
        self.assertEqual(response.status_code, 201, response.json())
        body = response.json()
        self.assertEqual(body["session_type"], "walk_in")
        self.assertEqual(body["room"], "Room 3")
        self.assertEqual(body["walk_in_capacity"], 6)
        self.assertEqual(body["slots_created"], 0)
        self.assertEqual(Slot.objects.count(), 0)

    def test_api_appointment_session_is_the_default(self):
        response = self.post_schedule(self.admin_client(), start_time="09:00", end_time="10:00")
        self.assertEqual(response.json()["session_type"], "appointment")
        self.assertIsNone(response.json()["walk_in_capacity"])
        self.assertGreater(response.json()["slots_created"], 0)

    def test_api_refuses_overlapping_walk_in_session(self):
        client = self.admin_client()
        self.post_schedule(client, start_time="09:00", end_time="12:00")
        response = self.post_schedule(client, session_type="walk_in", start_time="11:00", end_time="13:00")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(DoctorSchedule.objects.filter(session_type=WALK_IN).count(), 0)   # rolled back

    def test_doctor_with_only_walk_in_sessions_is_ready(self):
        client = self.admin_client()
        self.post_schedule(client, session_type="walk_in")
        doctors = client.get("/api/v1/clinical-setup/practitioners/").json()
        self.assertEqual(doctors[0]["setup_state"], "ready")
