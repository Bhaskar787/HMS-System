"""Tests for the patient portal: register, link, log in, me."""

from datetime import date

from django.core.cache import cache
from django.test import TestCase
from rest_framework.test import APIClient

from apps.core.models import Facility, SecurityAuditEvent
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient
from apps.patients.services import register_patient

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