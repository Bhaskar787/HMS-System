from django.test import TestCase

# Create your tests here.
import datetime as dt

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from .models import Appointment, DoctorSchedule, Slot
from .services import generate_slots, weekday_of


class AppointmentApiTests(TestCase):
    def setUp(self):
        self.day = timezone.localdate() + dt.timedelta(days=7)          # a date safely in the future
        DoctorSchedule.objects.create(
            facility_id=1, department_id=1, practitioner_id=1,
            weekday=weekday_of(self.day), start_time=dt.time(9), end_time=dt.time(12),
            slot_minutes=10, valid_from=timezone.localdate(),
        )
        generate_slots(self.day, self.day)                               # 18 slots
        self.slots = list(Slot.objects.order_by("start_at"))
        self.client = APIClient()
        user = get_user_model().objects.create_user(username="reception", password="x")
        self.client.force_authenticate(user)                             # skip the login step in tests

    def free(self):
        return self.client.get("/api/v1/scheduling/slots/free/", {"practitioner_id": 1, "date": self.day})

    def book(self, patient_id, slot, channel="counter"):
        return self.client.post(
            "/api/v1/scheduling/appointments/",
            {"patient_id": patient_id, "slot_id": slot.id, "channel": channel}, format="json",
        )

    def test_login_required(self):
        self.assertIn(APIClient().get("/api/v1/scheduling/appointments/").status_code, (401, 403))

    def test_free_slots_lists_18(self):
        response = self.free()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 18)

    def test_book_then_slot_disappears_from_free_list(self):
        response = self.book(101, self.slots[0])
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["status"], "booked")
        self.assertEqual(len(self.free().json()), 17)

    def test_double_booking_returns_409(self):
        self.book(101, self.slots[0])
        response = self.book(202, self.slots[0])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()["detail"], "This slot is already booked.")

    def test_bad_input_returns_400(self):
        response = self.client.post("/api/v1/scheduling/appointments/", {"slot_id": "abc"}, format="json")
        self.assertEqual(response.status_code, 400)

    def test_cancel_check_in_complete(self):
        appt = self.book(101, self.slots[0]).json()
        url = f"/api/v1/scheduling/appointments/{appt['id']}"
        cancel = self.client.post(f"{url}/cancel/", {"reason": "Patient called"}, format="json")
        self.assertEqual(cancel.json()["status"], "cancelled")
        appt2 = self.book(202, self.slots[0]).json()                     # slot is free again
        url2 = f"/api/v1/scheduling/appointments/{appt2['id']}"
        self.assertEqual(self.client.post(f"{url2}/check-in/").json()["status"], "checked_in")
        self.assertEqual(self.client.post(f"{url2}/complete/").json()["status"], "completed")

    def test_online_hold_and_confirm(self):
        held = self.book(301, self.slots[0], channel="online").json()
        self.assertEqual(held["status"], "held")
        self.assertEqual(len(self.free().json()), 17)                    # a live hold occupies the slot
        confirmed = self.client.post(f"/api/v1/scheduling/appointments/{held['id']}/confirm/")
        self.assertEqual(confirmed.json()["status"], "booked")

    def test_expired_hold_frees_slot_and_confirm_fails(self):
        held = self.book(301, self.slots[0], channel="online").json()
        Appointment.objects.filter(pk=held["id"]).update(hold_expires_at=timezone.now() - dt.timedelta(seconds=1))
        self.assertEqual(len(self.free().json()), 18)                    # expired hold counts as free
        response = self.client.post(f"/api/v1/scheduling/appointments/{held['id']}/confirm/")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Appointment.objects.get(pk=held["id"]).status, "expired")

    def test_unknown_appointment_returns_404(self):
        self.assertEqual(self.client.post("/api/v1/scheduling/appointments/99999/check-in/").status_code, 404)

    def test_list_filtered_by_patient(self):
        self.book(101, self.slots[0])
        self.book(202, self.slots[1])
        response = self.client.get("/api/v1/scheduling/appointments/", {"patient_id": 101})
        self.assertEqual(len(response.json()), 1)