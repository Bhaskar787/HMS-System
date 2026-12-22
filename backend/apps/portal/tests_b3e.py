"""Facility, module, ownership and abuse regressions for the patient portal."""
from datetime import date
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from apps.core.models import Facility, SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.identity.sessions import issue_tokens
from apps.scheduling.models import Appointment
from apps.scheduling import services
from apps.scheduling.scope import patient_scope
from . import tests as booking_tests
from .tests_helpers import CapturedSMS, OTP_TEST_KEY

BASE = "/api/v1/portal/"


@override_settings(PORTAL_FACILITY_CODE="A01", DEBUG=True, HMS_ENVIRONMENT="test",
                   PAYMENT_MODE="demo", PORTAL_DEMO_CONFIRMATION_ENABLED=True,
                   PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY, PORTAL_OTP_RESEND_SECONDS=0)
class PortalAuthorizationTests(TestCase):
    as_patient = booking_tests.PortalBookingTests.as_patient
    book = booking_tests.PortalBookingTests.book
    free = booking_tests.PortalBookingTests.free
    def setUp(self):
        booking_tests.PortalBookingTests.setUp(self)
        cache.clear()
        self.other = Facility.objects.create(code="B02", name="Other", group_code="B02")
        set_module_enabled(self.other, "portal", True)
        self.sms = CapturedSMS()
        provider = patch("apps.portal.otp.sms_provider", return_value=self.sms)
        provider.start()
        self.addCleanup(provider.stop)

    def post(self, path, data=None, **headers):
        return self.client.post(BASE + path, data or {}, format="json", **headers)

    def toggle(self, module, enabled):
        set_module_enabled(self.facility, module, enabled)

    def jwt(self):
        token = issue_tokens(self.sita.user, "patient")
        self.client.force_authenticate(None)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token.access_token}")
        return str(token)

    def test_capabilities_reflect_modules_without_disclosing_facility(self):
        self.toggle("registration", False)
        result = self.client.get(BASE + "capabilities/").json()
        self.assertTrue(result["portal_available"])
        self.assertFalse(result["registration_available"])
        self.assertTrue(result["appointments_available"])
        self.assertNotIn("facility", result)

    @override_settings(PORTAL_FACILITY_CODE="")
    def test_missing_configuration_fails_closed(self):
        self.assertFalse(self.client.get(BASE + "capabilities/").json()["portal_available"])
        self.assertEqual(self.post("login/", {"phone": self.sita.phone}).status_code, 503)
        self.assertEqual(self.client.get(BASE + "doctors/").status_code, 503)

    @override_settings(PORTAL_FACILITY_CODE="NOT-FOUND")
    def test_unknown_facility_never_falls_back(self):
        self.assertEqual(self.post("register/", {}).status_code, 503)

    def test_inactive_facility_denied(self):
        self.facility.is_active = False
        self.facility.save(update_fields=["is_active"])
        self.assertEqual(self.client.get(BASE + "me/").status_code, 503)
        self.assertEqual(self.post("login/", {"phone": self.sita.phone}).status_code, 503)

    def test_client_cannot_select_another_facility(self):
        for path, headers in [("me/?facility=B02", {}), ("me/", {"HTTP_X_FACILITY_CODE": "B02"}),
                              ("me/?facility_id=2", {}), ("me/", {"HTTP_X_DEPARTMENT_CODE": "MED"})]:
            self.assertEqual(self.client.get(BASE + path, **headers).status_code, 403)
        self.assertEqual(self.post("appointments/", {"slot_id": self.slots[0].pk, "facility_id": self.other.pk}).status_code, 403)

    def test_portal_disabled_blocks_public_and_private_operations(self):
        self.toggle("portal", False)
        for path in ("me/", "doctors/", "appointments/"):
            self.assertEqual(self.client.get(BASE + path).status_code, 403)
        for path in ("login/", "register/", "link/", "otp/verify/"):
            self.assertEqual(self.post(path).status_code, 403)
        self.assertFalse(self.client.get(BASE + "capabilities/").json()["portal_available"])

    def test_registration_disabled_preserves_existing_login(self):
        self.toggle("registration", False)
        self.assertEqual(self.post("register/", {}).status_code, 403)
        self.assertEqual(self.post("link/", {}).status_code, 403)
        challenge = self.post("login/", {"phone": self.sita.phone}).json()
        result = self.post("otp/verify/", {"purpose": "login", "challenge_id": challenge["challenge_id"], "code": self.sms.code})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(self.client.get(BASE + "me/").status_code, 200)

    def test_registration_challenge_cannot_complete_after_disable(self):
        challenge = self.post("register/", {"name": "New Patient", "sex": "F", "dob": "1990-01-01",
                                            "phone": "9822222222", "consent": True}).json()
        self.toggle("registration", False)
        result = self.post("otp/verify/", {"purpose": "register", "challenge_id": challenge["challenge_id"], "code": self.sms.code})
        self.assertEqual(result.status_code, 403)

    def test_link_challenge_cannot_complete_after_disable(self):
        challenge = self.post("link/", {"uhid": "unknown", "phone": "9822222222", "consent": True}).json()
        self.toggle("registration", False)
        self.assertEqual(self.post("otp/verify/", {"purpose": "link", "challenge_id": challenge["challenge_id"],
                                                 "code": "123456"}).status_code, 403)

    def test_disabled_portal_rejects_jwt_refresh_but_allows_logout(self):
        refresh = self.jwt()
        self.toggle("portal", False)
        self.assertEqual(self.client.get(BASE + "me/").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": refresh}, format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/auth/logout/", {"refresh": refresh}, format="json").status_code, 200)

    def test_logout_available_when_facility_inactive(self):
        refresh = self.jwt()
        self.facility.is_active = False
        self.facility.save(update_fields=["is_active"])
        self.assertEqual(self.client.post("/api/v1/auth/logout/", {"refresh": refresh}, format="json").status_code, 200)

    def test_appointments_disabled_preserves_history_and_cancellation(self):
        appt = self.book(self.slots[0]).json()
        self.toggle("appointments", False)
        self.assertEqual(self.client.get(BASE + "doctors/").status_code, 403)
        self.assertEqual(self.free().status_code, 403)
        self.assertEqual(self.book(self.slots[1]).status_code, 403)
        self.assertEqual(self.post(f"appointments/{appt['id']}/pay/").status_code, 403)
        history = self.client.get(BASE + "appointments/")
        self.assertEqual(history.status_code, 200)
        self.assertFalse(history.json()["results"][0]["demo_confirmation_enabled"])
        self.assertEqual(self.client.get(BASE + f"appointments/{appt['id']}/").status_code, 200)
        self.assertEqual(self.post(f"appointments/{appt['id']}/cancel/").status_code, 200)
        with self.assertRaises(Exception) as error:
            services.book(self.sita.patient_id, self.slots[1].pk, "online", scope=patient_scope(self.sita))
        from rest_framework.exceptions import PermissionDenied
        self.assertIsInstance(error.exception, PermissionDenied)

    def test_reenable_preserves_history(self):
        appt = self.book(self.slots[0]).json()
        self.toggle("appointments", False)
        self.toggle("portal", False)
        self.toggle("portal", True)
        self.toggle("appointments", True)
        self.assertEqual(self.client.get(BASE + f"appointments/{appt['id']}/").status_code, 200)
        self.assertTrue(Appointment.objects.filter(pk=appt["id"]).exists())

    def test_cross_patient_detail_cancel_and_pay_denied(self):
        appt = self.book(self.slots[0]).json()
        self.as_patient(self.ram)
        for path in (f"appointments/{appt['id']}/", f"appointments/{appt['id']}/cancel/", f"appointments/{appt['id']}/pay/"):
            response = self.client.get(BASE + path) if path.endswith(f"{appt['id']}/") else self.post(path)
            self.assertEqual(response.status_code, 404)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="appointment.access", result="failure").count(), 3)

    def test_ineligible_patient_cannot_read_or_book(self):
        self.sita.patient.is_restricted = True
        self.sita.patient.save(update_fields=["is_restricted"])
        self.assertIn(self.client.get(BASE + "me/").status_code, (401, 403))
        self.assertIn(self.book(self.slots[0]).status_code, (401, 403))

    def test_production_disables_new_online_holds(self):
        with override_settings(HMS_ENVIRONMENT="production"):
            result = self.book(self.slots[0])
            self.assertEqual(result.status_code, 503)
            self.assertFalse(self.client.get(BASE + "capabilities/").json()["booking_available"])
        self.assertFalse(Appointment.objects.exists())

    def test_cross_facility_slot_is_rejected(self):
        from apps.scheduling.models import Slot
        from apps.core.models import Department
        # Existing slot can be made foreign without changing its patient ownership.
        slot = self.slots[0]
        dept = Department.objects.create(facility=self.other, code="X", name="Other")
        Slot.objects.filter(pk=slot.pk).update(facility=self.other, department=dept)
        self.assertIn(self.book(slot).status_code, (403, 409))

    def test_staff_cannot_use_patient_endpoints(self):
        self.client.force_authenticate(self.doctor.staff.user)
        self.assertIn(self.client.get(BASE + "me/").status_code, (401, 403))

    def test_booking_throttle_is_account_scoped(self):
        with patch("apps.portal.throttling.PortalBookingThrottle.get_rate", return_value="2/min"):
            self.assertEqual(self.book(self.slots[0]).status_code, 201)
            self.assertEqual(self.book(self.slots[0]).status_code, 409)
            self.assertEqual(self.book(self.slots[1]).status_code, 429)

    def test_availability_and_cancel_throttle(self):
        with patch("apps.portal.throttling.PortalAvailabilityThrottle.get_rate", return_value="1/min"):
            self.assertEqual(self.free().status_code, 200)
            self.assertEqual(self.free().status_code, 429)
        appt = self.book(self.slots[0]).json()
        with patch("apps.portal.throttling.PortalCancelThrottle.get_rate", return_value="1/min"):
            self.assertEqual(self.post(f"appointments/{appt['id']}/cancel/").status_code, 200)
            self.assertEqual(self.post(f"appointments/{appt['id']}/cancel/").status_code, 429)

    def test_denial_audit_omits_contact_and_credentials(self):
        self.toggle("portal", False)
        self.post("login/", {"phone": self.sita.phone})
        event = SecurityAuditEvent.objects.filter(action="portal.authorization.denied").last()
        self.assertIsNotNone(event)
        self.assertNotIn(self.sita.phone, str(event.metadata))

    def test_otp_cannot_move_to_a_different_configured_facility(self):
        challenge = self.post("register/", {"name": "New Patient", "sex": "F", "dob": "1990-01-01",
                                            "phone": "9822222222", "consent": True}).json()
        with override_settings(PORTAL_FACILITY_CODE="B02"):
            response = self.post("otp/verify/", {"purpose": "register", "challenge_id": challenge["challenge_id"],
                                                  "code": self.sms.code})
        self.assertEqual(response.status_code, 400)
        from apps.patients.models import Patient
        self.assertFalse(Patient.objects.filter(name="New Patient").exists())

    def test_other_facility_account_cannot_sign_in(self):
        from apps.patients.models import Patient
        Patient.objects.filter(pk=self.sita.patient_id).update(registered_facility=self.other)
        response = self.post("login/", {"phone": self.sita.phone})
        self.assertEqual(response.status_code, 202)
        self.assertFalse(self.sms.messages)
        self.assertIn(self.client.get(BASE + "me/").status_code, (401, 403))

    def test_missing_otp_configuration_fails_closed(self):
        with patch("apps.portal.otp.sms_provider", side_effect=__import__(
                "apps.portal.sms", fromlist=["DeliveryUnavailable"]).DeliveryUnavailable()):
            self.assertEqual(self.post("login/", {"phone": self.sita.phone}).status_code, 503)
        self.assertFalse(self.sms.messages)


class PortalConfigurationTests(TestCase):
    @override_settings(PORTAL_OTP_PROVIDER="", PORTAL_OTP_HMAC_KEY="")
    def test_missing_provider_configuration_fails_closed(self):
        from apps.portal.sms import DeliveryUnavailable, sms_provider
        with self.assertRaises(DeliveryUnavailable):
            sms_provider()

    @override_settings(HMS_ENVIRONMENT="production", PORTAL_DEMO_CONFIRMATION_ENABLED=True)
    def test_production_demo_configuration_is_rejected_by_deploy_check(self):
        from apps.portal.checks import portal_deployment_checks
        self.assertIn("portal.E001", {item.id for item in portal_deployment_checks(None)})
        self.assertFalse(services.demo_confirmation_enabled())

    @override_settings(PORTAL_OTP_PROVIDER="invalid.provider", PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY)
    def test_invalid_provider_does_not_expose_configuration(self):
        from apps.portal.checks import portal_deployment_checks
        from apps.portal.sms import DeliveryUnavailable, sms_provider
        with self.assertRaises(DeliveryUnavailable):
            sms_provider()
        findings = portal_deployment_checks(None)
        self.assertIn("portal.E002", {item.id for item in findings})
        self.assertNotIn("invalid.provider", str(findings))


@override_settings(PORTAL_FACILITY_CODE="A01", PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY,
                   PORTAL_OTP_RESEND_SECONDS=0)
class PortalRegistrationConcurrencyTests(TransactionTestCase):
    def test_distinct_registrations_complete_without_lock_upgrade(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.db import close_old_connections, connections
        facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        set_module_enabled(facility, "portal", True)
        sms = CapturedSMS()
        barrier = Barrier(2)
        with patch("apps.portal.otp.sms_provider", return_value=sms):
            challenges = []
            for index in range(2):
                phone = f"980000010{index}"
                response = APIClient().post(BASE + "register/", {
                    "name": f"Test Patient {index}", "sex": "F", "dob": "1990-01-01",
                    "phone": phone, "consent": True}, format="json", REMOTE_ADDR=f"192.0.2.{index + 1}")
                self.assertEqual(response.status_code, 202)
                code = next(code for mobile, code in sms.messages if mobile == phone)
                challenges.append((response.data["challenge_id"], code))

            def verify(index):
                close_old_connections()
                try:
                    barrier.wait(timeout=15)
                    challenge, code = challenges[index]
                    return APIClient().post(BASE + "otp/verify/", {
                        "challenge_id": challenge, "purpose": "register", "code": code
                    }, format="json", REMOTE_ADDR=f"192.0.2.{index + 1}").status_code
                finally:
                    connections.close_all()

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(list(pool.map(verify, range(2))), [200, 200])
