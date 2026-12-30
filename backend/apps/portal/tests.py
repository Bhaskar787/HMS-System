"""Tests for the patient portal: register, link, log in, me; choose doctor and book."""

import datetime as dt
from datetime import date

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility, SecurityAuditEvent
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient
from apps.patients.services import register_patient
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.services import generate_slots, weekday_of
from apps.scheduling.tests_helpers import activate_doctor

from .tests_helpers import CapturedSMS, OTP_TEST_KEY, make_verified_account
from unittest.mock import patch
from .models import PatientAccount

PASSWORD = "Sita-pass-2083"




# ---------------------------------------------------------------------------
# Step 3: choose doctor and book
# ---------------------------------------------------------------------------

@override_settings(PORTAL_FACILITY_CODE="A01", DEBUG=True, HMS_ENVIRONMENT="test", PAYMENT_MODE="demo", PORTAL_DEMO_CONFIRMATION_ENABLED=True)
class PortalBookingTests(TestCase):
    def setUp(self):
        cache.clear()
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main Hospital", group_code="A01")
        from apps.core.modules import set_module_enabled
        set_module_enabled(self.facility, "portal", True)
        opd = Department.objects.create(facility=self.facility, code="OPD", name="General OPD")
        staff = StaffProfile.objects.create(
            staff_code="DOC-1", full_name="Dr Sunita Sharma", facility=self.facility,
            department=opd, designation="Doctor",
        )
        activate_doctor(staff)
        self.doctor = PractitionerProfile.objects.create(
            staff=staff, council=PractitionerProfile.Council.NMC, registration_no="NMC-P-1", specialty="Medicine",
        )
        self.day = timezone.localdate() + dt.timedelta(days=7)
        DoctorSchedule.objects.create(
            facility=self.facility, department=opd, practitioner=self.doctor,
            weekday=weekday_of(self.day), start_time=dt.time(9), end_time=dt.time(12),
            slot_minutes=10, valid_from=timezone.localdate(),
        )
        generate_slots(self.day, self.day)
        self.slots = list(Slot.objects.order_by("start_at"))
        self.sita = make_verified_account(
            name="Sita Kumari Rai", sex="F", dob=date(1990, 2, 3), phone="9800000001",
        )
        self.ram = make_verified_account(
            name="Ram Bahadur Thapa", sex="M", dob=date(1985, 5, 6), phone="9811111111",
        )
        self.client = APIClient()
        self.as_patient(self.sita)

    def as_patient(self, account):
        self.client.force_authenticate(account.user)

    def book(self, slot, **extra):
        return self.client.post("/api/v1/portal/appointments/", {"slot_id": slot.id, **extra}, format="json")

    def free(self):
        return self.client.get(
            "/api/v1/portal/slots/free/", {"practitioner_id": self.doctor.pk, "date_from": self.day},
        )

    # --- choose doctor ---

    def test_doctor_list_shows_only_what_a_patient_needs(self):
        doctors = self.client.get("/api/v1/portal/doctors/").json()
        self.assertEqual(doctors, [
            {"id": self.doctor.pk, "name": "Dr Sunita Sharma", "specialty": "Medicine", "department": "General OPD",
             "fee_npr": "500.00"},
        ])

    def test_free_slots(self):
        self.assertEqual(len(self.free().json()), 18)

    # --- book for me ---

    def test_book_is_held_for_me(self):
        response = self.book(self.slots[0])
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertEqual(body["status"], "held")                           # waits for payment
        self.assertIsNotNone(body["hold_expires_at"])
        self.assertEqual(body["doctor"], "Dr Sunita Sharma")
        self.assertEqual(Appointment.objects.get().patient_id, self.sita.patient_id)
        self.assertEqual(len(self.free().json()), 17)

    def test_patient_id_in_the_request_is_ignored(self):
        self.book(self.slots[0], patient_id=str(self.ram.patient_id))      # tries to book as Ram
        self.assertEqual(Appointment.objects.get().patient_id, self.sita.patient_id)

    def test_taken_slot_is_409(self):
        self.book(self.slots[0])
        self.as_patient(self.ram)
        self.assertEqual(self.book(self.slots[0]).status_code, 409)

    def test_one_appointment_per_doctor_per_day(self):
        self.book(self.slots[0])
        self.assertEqual(self.book(self.slots[1]).status_code, 409)

    # --- my appointments ---

    def test_i_see_only_my_appointments(self):
        mine = self.book(self.slots[0]).json()
        self.as_patient(self.ram)
        self.book(self.slots[1])
        self.as_patient(self.sita)
        listed = self.client.get("/api/v1/portal/appointments/").json()["results"]
        self.assertEqual([a["id"] for a in listed], [mine["id"]])

    def test_someone_elses_appointment_is_404(self):
        sitas = self.book(self.slots[0]).json()
        self.as_patient(self.ram)
        self.assertEqual(self.client.get(f"/api/v1/portal/appointments/{sitas['id']}/").status_code, 404)
        cancel = self.client.post(f"/api/v1/portal/appointments/{sitas['id']}/cancel/", {}, format="json")
        self.assertEqual(cancel.status_code, 404)
        self.assertEqual(Appointment.objects.get(pk=sitas["id"]).status, "held")   # untouched

    def test_cancel_my_appointment_frees_the_slot(self):
        mine = self.book(self.slots[0]).json()
        response = self.client.post(f"/api/v1/portal/appointments/{mine['id']}/cancel/", {}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "cancelled")
        self.assertEqual(response.json()["cancel_reason"], "Cancelled by the patient online")
        self.assertEqual(len(self.free().json()), 18)

    # --- who may use these endpoints ---

    def test_login_required(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get("/api/v1/portal/doctors/").status_code, (401, 403))

    def test_staff_without_patient_account_is_refused(self):
        staff_user = StaffProfile.objects.get(staff_code="DOC-1")
        user = get_user_model().objects.create_user(username="desk", password="x")
        staff_user.user = user
        staff_user.save()
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get("/api/v1/portal/appointments/").status_code, 403)

    # --- Step 4: pay (demo) ---

    def pay(self, appt_id):
        return self.client.post(f"/api/v1/portal/appointments/{appt_id}/pay/")

    def test_book_shows_the_fee(self):
        listed = self.client.get("/api/v1/portal/doctors/").json()[0]["fee_npr"]
        self.assertEqual(self.book(self.slots[0]).json()["fee_npr"], "500.00")
        self.assertEqual(listed, "500.00")                                 # same fee before and after reserving

    @override_settings(DEBUG=True, HMS_ENVIRONMENT="test", PORTAL_DEMO_CONFIRMATION_ENABLED=True, PAYMENT_MODE="demo")
    def test_demo_pay_turns_held_into_booked(self):
        held = self.book(self.slots[0]).json()
        response = self.pay(held["id"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "booked")
        self.assertEqual(response.json()["payment"], {"mode": "demo", "amount_npr": "500.00"})
        self.assertIsNone(response.json()["hold_expires_at"])

    @override_settings(DEBUG=True, HMS_ENVIRONMENT="test", PORTAL_DEMO_CONFIRMATION_ENABLED=True, PAYMENT_MODE="demo")
    def test_pay_after_ten_minutes_is_refused(self):
        held = self.book(self.slots[0]).json()
        Appointment.objects.filter(pk=held["id"]).update(hold_expires_at=timezone.now() - dt.timedelta(seconds=1))
        response = self.pay(held["id"])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Appointment.objects.get(pk=held["id"]).status, "expired")
        self.assertEqual(len(self.free().json()), 18)                      # slot is free again

    @override_settings(DEBUG=True, HMS_ENVIRONMENT="test", PORTAL_DEMO_CONFIRMATION_ENABLED=True, PAYMENT_MODE="demo")
    def test_cannot_pay_twice(self):
        held = self.book(self.slots[0]).json()
        self.pay(held["id"])
        self.assertEqual(self.pay(held["id"]).status_code, 409)

    @override_settings(DEBUG=True, HMS_ENVIRONMENT="test", PORTAL_DEMO_CONFIRMATION_ENABLED=True, PAYMENT_MODE="demo")
    def test_cannot_pay_someone_elses(self):
        sitas = self.book(self.slots[0]).json()
        self.as_patient(self.ram)
        self.assertEqual(self.pay(sitas["id"]).status_code, 404)
        self.assertEqual(Appointment.objects.get(pk=sitas["id"]).status, "held")

    def test_demo_pay_switched_off_changes_nothing(self):
        held = self.book(self.slots[0]).json()
        with override_settings(PAYMENT_MODE="off"):
            self.assertEqual(self.pay(held["id"]).status_code, 503)
        self.assertEqual(Appointment.objects.get(pk=held["id"]).status, "held")

    @override_settings(DEBUG=True, HMS_ENVIRONMENT="test", PORTAL_DEMO_CONFIRMATION_ENABLED=True, PAYMENT_MODE="demo", PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY)
    def test_full_online_flow(self):
        """Register -> login -> doctor -> slot -> book -> pay -> booked, as the frontend will do it."""
        cache.clear()
        client = APIClient()
        sms = CapturedSMS()
        with patch("apps.portal.otp.sms_provider", return_value=sms):
            challenge = client.post("/api/v1/portal/register/", {
                "name": "Hari Prasad Rai", "sex": "M", "dob": "1980-01-01",
                "phone": "9822222222", "consent": True,
            }, format="json").json()
        token = client.post("/api/v1/portal/otp/verify/", {
            "challenge_id": challenge["challenge_id"], "purpose": "register", "code": sms.code,
        }, format="json").json()["access"]
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        doctor_id = client.get("/api/v1/portal/doctors/").json()[0]["id"]
        slot_id = client.get("/api/v1/portal/slots/free/", {"practitioner_id": doctor_id, "date_from": self.day}).json()[3]["id"]
        held = client.post("/api/v1/portal/appointments/", {"slot_id": slot_id}, format="json").json()
        self.assertEqual(held["status"], "held")
        paid = client.post(f"/api/v1/portal/appointments/{held['id']}/pay/").json()
        self.assertEqual(paid["status"], "booked")
        self.assertEqual(client.get("/api/v1/portal/appointments/").json()["results"][0]["status"], "booked")
