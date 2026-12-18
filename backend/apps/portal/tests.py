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

from . import services
from .models import PatientAccount

PASSWORD = "Sita-pass-2083"


class PortalAuthTests(TestCase):
    def setUp(self):
        cache.clear()                                   # the throttle counts live in the cache
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main Hospital", group_code="A01")
        self.client = APIClient()

    def register(self, **changes):
        body = {
            "name": "Sita Kumari Rai", "sex": "F", "dob": "1990-02-03",
            "phone": "9800000001", "email": "Sita@Example.com",
            "password": PASSWORD, "consent": True,
        }
        body.update(changes)
        return self.client.post("/api/v1/portal/register/", body, format="json")

    def login(self, login, password=PASSWORD):
        return self.client.post("/api/v1/portal/login/", {"login": login, "password": password}, format="json")

    def desk_patient(self, phone="9811111111"):
        """A patient registered at the counter (no online login yet)."""
        return register_patient(
            facility=self.facility,
            data={"name": "Ram Bahadur Thapa", "sex": "M", "dob": date(1985, 5, 6),
                  "contacts": [{"kind": "mobile", "value": phone, "is_primary": True}]},
            registered_by=None,
        )

    # --- register ---

    def test_register_creates_patient_account_and_logs_in(self):
        response = self.register()
        self.assertEqual(response.status_code, 201)
        body = response.json()
        self.assertIn("access", body)
        self.assertTrue(body["account"]["uhid"].startswith("A01-"))
        self.assertEqual(body["account"]["email"], "sita@example.com")     # stored in lower case
        account = PatientAccount.objects.get()
        self.assertEqual(account.patient.contacts.count(), 2)              # phone and email on the record
        self.assertEqual(account.patient.consents.count(), 1)              # privacy notice recorded

    def test_register_with_email_only(self):
        self.assertEqual(self.register(phone="").status_code, 201)

    def test_register_without_email_field_at_all(self):
        body = {"name": "Hari Prasad Rai", "sex": "M", "dob": "1980-01-01",
                "phone": "9833333333", "password": PASSWORD, "consent": True}       # no "email" key
        self.assertEqual(self.client.post("/api/v1/portal/register/", body, format="json").status_code, 201)

    def test_register_without_phone_field_at_all(self):
        body = {"name": "Gita Devi Rai", "sex": "F", "dob": "1982-01-01",
                "email": "gita@example.com", "password": PASSWORD, "consent": True}  # no "phone" key
        self.assertEqual(self.client.post("/api/v1/portal/register/", body, format="json").status_code, 201)

    def test_register_needs_phone_or_email(self):
        self.assertEqual(self.register(phone="", email="").status_code, 400)

    def test_register_needs_consent(self):
        self.assertEqual(self.register(consent=False).status_code, 400)

    def test_register_refuses_weak_password(self):
        self.assertEqual(self.register(password="12345").status_code, 400)

    def test_same_phone_cannot_register_twice(self):
        self.register()
        response = self.register(name="Another Person", email="")
        self.assertEqual(response.status_code, 409)

    def test_existing_desk_patient_is_told_to_link(self):
        self.desk_patient()
        response = self.register(name="Ram Bahadur Thapa", sex="M", dob="1985-05-06", phone="9822222222", email="")
        self.assertEqual(response.status_code, 409)
        self.assertIn("Link my record", response.json()["detail"])
        self.assertEqual(Patient.objects.count(), 1)                       # no second UHID

    # --- link ---

    def link(self, uhid, login):
        return self.client.post(
            "/api/v1/portal/link/",
            {"uhid": uhid, "login": login, "password": PASSWORD, "consent": True}, format="json",
        )

    def test_link_existing_patient_with_uhid_and_phone(self):
        ram = self.desk_patient()
        response = self.link(ram.uhid.lower(), "+977 981-1111111")         # any format of the same phone
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["account"]["uhid"], ram.uhid)
        self.assertEqual(self.login("9811111111").status_code, 200)

    def test_link_with_wrong_phone_gives_one_generic_message(self):
        ram = self.desk_patient()
        wrong_phone = self.link(ram.uhid, "9899999999")
        unknown_uhid = self.link("A01-0099999-9", "9811111111")
        self.assertEqual(wrong_phone.status_code, 400)
        self.assertEqual(wrong_phone.json(), unknown_uhid.json())          # nothing to learn from the message

    def test_record_can_be_linked_only_once(self):
        ram = self.desk_patient()
        self.link(ram.uhid, "9811111111")
        self.assertEqual(self.link(ram.uhid, "9811111111").status_code, 409)

    # --- login and me ---

    def test_login_with_phone_or_email(self):
        self.register()
        for login in ("9800000001", "+977-9800000001", "SITA@example.com"):
            self.assertEqual(self.login(login).status_code, 200, login)

    def test_wrong_password_is_401(self):
        self.register()
        self.assertEqual(self.login("9800000001", "wrong-password").status_code, 401)

    def test_me_shows_own_details(self):
        token = self.register().json()["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        response = self.client.get("/api/v1/portal/me/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["name"], "Sita Kumari Rai")

    def test_me_needs_login(self):
        self.assertIn(self.client.get("/api/v1/portal/me/").status_code, (401, 403))

    def test_patient_token_cannot_open_staff_endpoints(self):
        token = self.register().json()["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}", HTTP_X_FACILITY_CODE="A01")
        self.assertEqual(self.client.get("/api/v1/patients/search/", {"q": "sita"}).status_code, 403)
        self.assertEqual(self.client.get("/api/v1/scheduling/appointments/").status_code, 403)

    def test_audit_has_no_personal_details(self):
        self.register()
        self.login("9800000001")
        for event in SecurityAuditEvent.objects.filter(action__startswith="portal."):
            text = str(event.metadata) + event.resource_id
            self.assertNotIn("9800000001", text)
            self.assertNotIn("sita", text.lower())

    def test_too_many_attempts_are_throttled(self):
        codes = [self.login("9800000001", "wrong").status_code for _ in range(25)]
        self.assertIn(429, codes)


# ---------------------------------------------------------------------------
# Step 3: choose doctor and book
# ---------------------------------------------------------------------------

class PortalBookingTests(TestCase):
    def setUp(self):
        cache.clear()
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main Hospital", group_code="A01")
        opd = Department.objects.create(facility=self.facility, code="OPD", name="General OPD")
        staff = StaffProfile.objects.create(
            staff_code="DOC-1", full_name="Dr Sunita Sharma", facility=self.facility,
            department=opd, designation="Doctor",
        )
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
        self.sita = services.register_account(
            name="Sita Kumari Rai", sex="F", dob=date(1990, 2, 3), phone="9800000001", password=PASSWORD,
        )
        self.ram = services.register_account(
            name="Ram Bahadur Thapa", sex="M", dob=date(1985, 5, 6), phone="9811111111", password=PASSWORD,
        )
        self.client = APIClient()
        self.as_patient(self.sita)

    def as_patient(self, account):
        self.client.force_authenticate(account.user)

    def book(self, slot, **extra):
        return self.client.post("/api/v1/portal/appointments/", {"slot_id": slot.id, **extra}, format="json")

    def free(self):
        return self.client.get(
            "/api/v1/portal/slots/free/", {"practitioner_id": self.doctor.pk, "date": self.day},
        )

    # --- choose doctor ---

    def test_doctor_list_shows_name_department_specialty_only(self):
        doctors = self.client.get("/api/v1/portal/doctors/").json()
        self.assertEqual(doctors, [
            {"id": self.doctor.pk, "name": "Dr Sunita Sharma", "specialty": "Medicine", "department": "General OPD"},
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
        listed = self.client.get("/api/v1/portal/appointments/").json()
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
        self.assertEqual(self.book(self.slots[0]).json()["fee_npr"], "500.00")

    @override_settings(PAYMENT_MODE="demo")
    def test_demo_pay_turns_held_into_booked(self):
        held = self.book(self.slots[0]).json()
        response = self.pay(held["id"])
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "booked")
        self.assertEqual(response.json()["payment"], {"mode": "demo", "amount_npr": "500.00"})
        self.assertIsNone(response.json()["hold_expires_at"])

    @override_settings(PAYMENT_MODE="demo")
    def test_pay_after_ten_minutes_is_refused(self):
        held = self.book(self.slots[0]).json()
        Appointment.objects.filter(pk=held["id"]).update(hold_expires_at=timezone.now() - dt.timedelta(seconds=1))
        response = self.pay(held["id"])
        self.assertEqual(response.status_code, 409)
        self.assertEqual(Appointment.objects.get(pk=held["id"]).status, "expired")
        self.assertEqual(len(self.free().json()), 18)                      # slot is free again

    @override_settings(PAYMENT_MODE="demo")
    def test_cannot_pay_twice(self):
        held = self.book(self.slots[0]).json()
        self.pay(held["id"])
        self.assertEqual(self.pay(held["id"]).status_code, 409)

    @override_settings(PAYMENT_MODE="demo")
    def test_cannot_pay_someone_elses(self):
        sitas = self.book(self.slots[0]).json()
        self.as_patient(self.ram)
        self.assertEqual(self.pay(sitas["id"]).status_code, 404)
        self.assertEqual(Appointment.objects.get(pk=sitas["id"]).status, "held")

    @override_settings(PAYMENT_MODE="off")
    def test_demo_pay_switched_off_changes_nothing(self):
        held = self.book(self.slots[0]).json()
        self.assertEqual(self.pay(held["id"]).status_code, 503)
        self.assertEqual(Appointment.objects.get(pk=held["id"]).status, "held")

    @override_settings(PAYMENT_MODE="demo")
    def test_full_online_flow(self):
        """Register -> login -> doctor -> slot -> book -> pay -> booked, as the frontend will do it."""
        cache.clear()
        client = APIClient()
        client.post("/api/v1/portal/register/", {
            "name": "Hari Prasad Rai", "sex": "M", "dob": "1980-01-01",
            "email": "hari@example.com", "password": PASSWORD, "consent": True,
        }, format="json")
        token = client.post("/api/v1/portal/login/", {"login": "hari@example.com", "password": PASSWORD},
                            format="json").json()["access"]
        client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        doctor_id = client.get("/api/v1/portal/doctors/").json()[0]["id"]
        slot_id = client.get("/api/v1/portal/slots/free/", {"practitioner_id": doctor_id, "date": self.day}).json()[3]["id"]
        held = client.post("/api/v1/portal/appointments/", {"slot_id": slot_id}, format="json").json()
        self.assertEqual(held["status"], "held")
        paid = client.post(f"/api/v1/portal/appointments/{held['id']}/pay/").json()
        self.assertEqual(paid["status"], "booked")
        self.assertEqual(client.get("/api/v1/portal/appointments/").json()[0]["status"], "booked")