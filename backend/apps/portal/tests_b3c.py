"""Phase B3C security regressions. All SMS delivery is captured in memory."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from unittest.mock import patch
from importlib import import_module
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import close_old_connections, connection
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility, SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.identity.models import RoleAssignment, RolePermission, StaffProfile, ModulePermission
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient, PatientContact
from apps.patients.services import register_patient
from .models import AssistedVerification, OTPChallenge, PatientAccount
from .tests_helpers import CapturedSMS, OTP_TEST_KEY, make_verified_account

BASE = "/api/v1/portal/"


@override_settings(PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY, PORTAL_OTP_RESEND_SECONDS=0)
@override_settings(PORTAL_FACILITY_CODE="A01")
class PatientOTPTests(TestCase):
    def setUp(self):
        cache.clear()
        self.facility = Facility.objects.create(code="A01", name="Hospital", group_code="A01")
        set_module_enabled(self.facility, "portal", True)
        self.sms = CapturedSMS()
        self.provider = patch("apps.portal.otp.sms_provider", return_value=self.sms)
        self.provider.start()
        self.addCleanup(self.provider.stop)
        self.client = APIClient()
        self.registration = {"name": "Sita Rai", "sex": "F", "dob": "1990-02-03",
                             "phone": "9800000001", "consent": True}

    def post(self, path, data):
        return self.client.post(BASE + path, data, format="json")

    def start(self, purpose="register", data=None):
        response = self.post(purpose + "/", data or self.registration)
        self.assertEqual(response.status_code, 202, response.data)
        return response.data["challenge_id"]

    def verify(self, challenge, purpose="register", code=None):
        return self.post("otp/verify/", {"challenge_id": challenge, "purpose": purpose,
                                        "code": code or self.sms.code})

    def register(self):
        response = self.verify(self.start())
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def test_registration_otp_cannot_complete_after_facility_deactivation(self):
        challenge = self.start()
        Facility.objects.filter(pk=self.facility.pk).update(is_active=False)
        self.assertEqual(self.verify(challenge).status_code, 503)
        self.assertFalse(Patient.objects.exists())
        self.assertFalse(PatientAccount.objects.exists())
        self.assertFalse(SecurityAuditEvent.objects.filter(action="portal.account.activated").exists())

    def desk(self, phone="9811111111", verified=True, name="Ram Thapa"):
        return register_patient(facility=self.facility, registered_by=None, data={
            "name": name, "sex": "M", "dob": date(1980, 1, 2),
            "contacts": [{"kind": "mobile", "value": phone, "is_primary": True, "is_verified": verified}],
        })

    def authorize(self, patient, phone):
        sync_rbac()
        set_module_enabled(self.facility, "portal", True)
        user = get_user_model().objects.create_user(username="authorized-registrar")
        StaffProfile.objects.create(user=user, staff_code="REG1", full_name="Registrar", facility=self.facility)
        from django.contrib.auth.models import Group
        group = Group.objects.get(name="Front office")
        RolePermission.objects.get_or_create(group=group, permission=ModulePermission.objects.get(code="portal.recover_account"))
        RoleAssignment.objects.create(user=user, group=group, facility=self.facility, valid_from=timezone.localdate())
        self.client.force_authenticate(user)
        result = self.client.post(f"{BASE}recovery/{patient.pk}/", {
            "phone": phone, "reason": "identity_review", "in_person_verified": True}, format="json")
        self.client.force_authenticate(None)
        self.assertEqual(result.status_code, 201, result.data)
        return result.data["recovery_ticket"]

    def test_register_requires_verification_and_preserves_uhid_consent(self):
        challenge = self.start()
        self.assertFalse(Patient.objects.exists())
        self.assertFalse(PatientAccount.objects.exists())
        response = self.verify(challenge)
        self.assertEqual(response.status_code, 200)
        account = PatientAccount.objects.get()
        self.assertTrue(account.is_verified and account.phone_verified_at)
        self.assertFalse(account.user.has_usable_password())
        self.assertTrue(account.patient.uhid.startswith("A01-"))
        self.assertEqual(account.patient.consents.get(kind="treatment_and_data").text_version, "2026-12")
        self.assertEqual(account.patient.consents.get(kind="portal_link").text_version, "2026-12")
        self.assertEqual(self.verify(challenge).status_code, 400)

    def test_consent_and_mobile_required(self):
        for change in ({"consent": False}, {"phone": ""}, {"phone": "123"}):
            self.assertEqual(self.post("register/", {**self.registration, **change}).status_code, 400)
        self.assertFalse(Patient.objects.exists())

    def test_duplicate_patient_rolls_back(self):
        self.desk()
        challenge = self.start(data={**self.registration, "name": "Ram Thapa", "sex": "M", "dob": "1980-01-02"})
        self.assertEqual(self.verify(challenge).status_code, 409)
        self.assertEqual(Patient.objects.count(), 1)
        self.assertFalse(PatientAccount.objects.exists())

    def test_link_needs_code_and_preserves_record(self):
        patient = self.desk()
        ticket = self.authorize(patient, "9811111111")
        challenge = self.start("link", {"uhid": patient.uhid, "phone": "9811111111",
            "consent": True, "recovery_ticket": ticket})
        self.assertFalse(PatientAccount.objects.exists())
        result = self.verify(challenge, "link")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual(PatientAccount.objects.get().patient_id, patient.pk)
        self.assertEqual(Patient.objects.count(), 1)
        self.assertTrue(patient.consents.filter(kind="portal_link").exists())

    def test_historical_verified_contact_cannot_link_without_identity_review(self):
        patient = self.desk(verified=True)
        challenge = self.start("link", {"uhid": patient.uhid, "phone": "9811111111", "consent": True})
        self.assertEqual(self.verify(challenge, "link", "000000").status_code, 400)
        self.assertFalse(self.sms.messages)

    def test_unknown_wrong_and_replacement_contacts_do_not_deliver(self):
        patient = self.desk()
        for uhid, phone in ((patient.uhid, "9822222222"), ("A01-9999999-9", "9811111111")):
            challenge = self.start("link", {"uhid": uhid, "phone": phone, "consent": True})
            self.assertEqual(self.verify(challenge, "link", "000000").status_code, 400)
        self.assertEqual(self.sms.messages, [])
        self.assertFalse(PatientAccount.objects.exists())

    def test_shared_and_unverified_numbers_require_assistance(self):
        patient = self.desk(verified=False)
        challenge = self.start("link", {"uhid": patient.uhid, "phone": "9811111111", "consent": True})
        self.assertEqual(self.verify(challenge, "link", "000000").status_code, 400)
        self.desk(phone="9811111111", name="Another Patient")
        self.assertEqual(self.sms.messages, [])

    def test_login_password_never_authenticates(self):
        self.register()
        result = self.post("login/", {"login": "9800000001", "password": "legacy"})
        self.assertEqual(result.status_code, 400)
        challenge = self.start("login", {"phone": "9800000001"})
        self.assertEqual(self.verify(challenge, "login").status_code, 200)

    def test_legacy_unverified_and_inactive_denied(self):
        account = make_verified_account(name="Legacy", sex="M", dob=date(1980, 1, 1), phone="9800000001")
        account.phone_verified_at = None
        account.save(update_fields=["phone_verified_at"])
        challenge = self.start("login", {"phone": account.phone})
        self.assertEqual(self.verify(challenge, "login", "000000").status_code, 400)
        account.phone_verified_at = timezone.now()
        account.is_active = False
        account.save(update_fields=["phone_verified_at", "is_active"])
        challenge = self.start("login", {"phone": account.phone})
        self.assertEqual(self.verify(challenge, "login", "000000").status_code, 400)

    def test_restricted_and_deceased_accounts_denied(self):
        account = make_verified_account(name="Private", sex="M", dob=date(1980, 1, 1), phone="9800000001")
        account.patient.is_restricted = True
        account.patient.save(update_fields=["is_restricted"])
        challenge = self.start("login", {"phone": account.phone})
        self.assertEqual(self.verify(challenge, "login", "000000").status_code, 400)
        account.patient.is_restricted = False
        account.patient.status = Patient.Status.DECEASED
        account.patient.save(update_fields=["is_restricted", "status"])
        challenge = self.start("login", {"phone": account.phone})
        self.assertEqual(self.verify(challenge, "login", "000000").status_code, 400)

    def test_wrong_code_persists_attempts_and_exhausts(self):
        challenge = self.start()
        for i in range(5):
            response = self.verify(challenge, code="999999" if self.sms.code != "999999" else "888888")
            self.assertEqual(response.status_code, 429 if i == 4 else 400)
        self.assertEqual(OTPChallenge.objects.get(pk=challenge).attempts, 5)
        self.assertEqual(self.verify(challenge).status_code, 429)

    def test_expiration_purpose_and_supersession(self):
        first = self.start()
        second = self.start()
        self.assertEqual(self.verify(first).status_code, 400)
        self.assertEqual(self.verify(second, "login").status_code, 400)
        OTPChallenge.objects.filter(pk=second).update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.verify(second).status_code, 400)

    @override_settings(PORTAL_OTP_RESEND_SECONDS=60)
    def test_resend_cooldown(self):
        self.start()
        response = self.post("register/", self.registration)
        self.assertEqual(response.status_code, 429)
        self.assertGreater(int(response["Retry-After"]), 0)

    @override_settings(PORTAL_OTP_CONTACT_SEND_LIMIT=2)
    def test_resend_limit_survives_purpose_changes(self):
        self.start()
        self.start("login", {"phone": "9800000001"})
        self.assertEqual(self.post("register/", self.registration).status_code, 429)

    def test_delivery_failure_invalidates_challenge(self):
        with patch.object(self.sms, "send_code", side_effect=RuntimeError("gateway failure")):
            self.assertEqual(self.post("register/", self.registration).status_code, 503)
        self.assertIsNotNone(OTPChallenge.objects.get().consumed_at)
        self.assertFalse(PatientAccount.objects.exists())

    def test_no_plaintext_codes_or_contacts_in_challenge_or_audit(self):
        challenge = self.start()
        row = OTPChallenge.objects.get(pk=challenge)
        self.assertNotIn(self.sms.code, row.code_digest)
        self.assertNotIn(self.registration["phone"], row.payload)
        for event in SecurityAuditEvent.objects.filter(action__startswith="portal."):
            self.assertNotIn(self.registration["phone"], str(event.metadata) + event.resource_id)
            self.assertNotIn(self.sms.code, str(event.metadata))

    def test_missing_provider_configuration_fails_closed(self):
        self.provider.stop()
        with override_settings(PORTAL_OTP_PROVIDER="", PORTAL_OTP_HMAC_KEY=""):
            self.assertEqual(self.post("register/", self.registration).status_code, 503)
        self.assertFalse(PatientAccount.objects.exists())

    def test_jwt_rotation_and_logout(self):
        tokens = self.register()
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + tokens["access"])
        self.assertEqual(self.client.get(BASE + "me/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.client.credentials()
        rotated = self.client.post("/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}).data
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": tokens["refresh"]}).status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/logout/", {"refresh": rotated["refresh"]}).status_code, 200)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + rotated["access"])
        self.assertEqual(self.client.get(BASE + "me/").status_code, 401)

    def test_legacy_recovery_requires_explicit_scoped_staff_and_otp(self):
        sync_rbac()
        set_module_enabled(self.facility, "portal", True)
        account = make_verified_account(name="Legacy", sex="M", dob=date(1980, 1, 1), phone="9800000001")
        account.phone_verified_at = None
        account.save(update_fields=["phone_verified_at"])
        user = get_user_model().objects.create_user(username="registrar", password="TestPassword!123")
        StaffProfile.objects.create(user=user, staff_code="R01", full_name="Registrar", facility=self.facility)
        from django.contrib.auth.models import Group
        group = Group.objects.get(name="Front office")
        RoleAssignment.objects.create(user=user, group=group, facility=self.facility, valid_from=timezone.localdate())
        endpoint = f"{BASE}recovery/{account.patient_id}/"
        body = {"phone": account.phone, "reason": "legacy_account", "in_person_verified": True}
        self.client.force_authenticate(user)
        self.assertEqual(self.client.post(endpoint, body, format="json").status_code, 403)
        RolePermission.objects.create(group=group, permission=ModulePermission.objects.get(code="portal.recover_account"))
        response = self.client.post(endpoint, body, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        ticket = response.data["recovery_ticket"]
        account.refresh_from_db()
        self.assertIsNone(account.phone_verified_at)
        self.client.force_authenticate(None)
        challenge = self.start("link", {"uhid": account.patient.uhid, "phone": account.phone,
            "consent": True, "recovery_ticket": ticket})
        self.assertIsNone(AssistedVerification.objects.get().consumed_at)
        self.assertEqual(self.verify(challenge, "link").status_code, 200)
        account.refresh_from_db()
        self.assertIsNotNone(account.phone_verified_at)
        self.assertIsNotNone(AssistedVerification.objects.get().consumed_at)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="portal.recovery.authorized", actor=user,
                                                         facility=self.facility).exists())

    def test_recovery_cannot_cross_facility_or_department_scope(self):
        sync_rbac()
        set_module_enabled(self.facility, "portal", True)
        other = Facility.objects.create(code="B02", name="Other", group_code="B02")
        dept = Department.objects.create(facility=self.facility, code="OPD", name="OPD")
        patient = self.desk()
        user = get_user_model().objects.create_user(username="dept")
        StaffProfile.objects.create(user=user, staff_code="D01", full_name="Staff", facility=self.facility, department=dept)
        from django.contrib.auth.models import Group
        group = Group.objects.get(name="Front office")
        RolePermission.objects.create(group=group, permission=ModulePermission.objects.get(code="portal.recover_account"))
        RoleAssignment.objects.create(user=user, group=group, facility=self.facility, department=dept, valid_from=timezone.localdate())
        self.client.force_authenticate(user)
        response = self.client.post(f"{BASE}recovery/{patient.pk}/", {"phone": "9811111111",
            "reason": "identity_review", "in_person_verified": True}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(AssistedVerification.objects.exists())

    def test_superuser_without_explicit_recovery_grant_cannot_authorize(self):
        sync_rbac()
        set_module_enabled(self.facility, "portal", True)
        patient = self.desk()
        user = get_user_model().objects.create_superuser(username="root", password="TestPassword!123")
        self.client.force_authenticate(user)
        response = self.client.post(f"{BASE}recovery/{patient.pk}/", {"phone": "9811111111",
            "reason": "identity_review", "in_person_verified": True}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(AssistedVerification.objects.exists())

    def test_recovery_rejects_shared_phone(self):
        patient = self.desk()
        self.desk(phone="9811111111", name="Another Patient")
        sync_rbac()
        set_module_enabled(self.facility, "portal", True)
        user = get_user_model().objects.create_user(username="registrar")
        StaffProfile.objects.create(user=user, staff_code="REG1", full_name="Registrar", facility=self.facility)
        from django.contrib.auth.models import Group
        group = Group.objects.get(name="Front office")
        RolePermission.objects.create(group=group, permission=ModulePermission.objects.get(code="portal.recover_account"))
        RoleAssignment.objects.create(user=user, group=group, facility=self.facility, valid_from=timezone.localdate())
        self.client.force_authenticate(user)
        response = self.client.post(f"{BASE}recovery/{patient.pk}/", {"phone": "9811111111",
            "reason": "identity_review", "in_person_verified": True}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertFalse(AssistedVerification.objects.exists())

    def test_recovery_cannot_target_another_facility(self):
        sync_rbac()
        set_module_enabled(self.facility, "portal", True)
        other = Facility.objects.create(code="B02", name="Other", group_code="B02")
        patient = register_patient(facility=other, registered_by=None, data={
            "name": "Other Patient", "sex": "M", "dob": date(1980, 1, 1)})
        user = get_user_model().objects.create_user(username="registrar")
        StaffProfile.objects.create(user=user, staff_code="REG1", full_name="Registrar", facility=self.facility)
        from django.contrib.auth.models import Group
        group = Group.objects.get(name="Front office")
        RolePermission.objects.create(group=group, permission=ModulePermission.objects.get(code="portal.recover_account"))
        RoleAssignment.objects.create(user=user, group=group, facility=self.facility, valid_from=timezone.localdate())
        self.client.force_authenticate(user)
        response = self.client.post(f"{BASE}recovery/{patient.pk}/", {"phone": "9811111111",
            "reason": "identity_review", "in_person_verified": True}, format="json")
        self.assertEqual(response.status_code, 404)
        self.assertFalse(AssistedVerification.objects.exists())

    def test_legacy_migration_preserves_records_and_staff_credentials(self):
        account = make_verified_account(name="Legacy", sex="M", dob=date(1980, 1, 1), phone="9800000001")
        account.user.set_password("OldPassword!123")
        account.user.save()
        staff = get_user_model().objects.create_user(username="staff", password="StaffPassword!123")
        original_version = account.user.session_version
        migration = import_module("apps.portal.migrations.0003_require_assisted_legacy_verification")
        migration.retire_legacy_credentials(__import__("django.apps", fromlist=["apps"]).apps,
                                             SimpleNamespace(connection=connection))
        account.refresh_from_db()
        account.user.refresh_from_db()
        staff.refresh_from_db()
        self.assertFalse(account.user.has_usable_password())
        self.assertGreater(account.user.session_version, original_version)
        self.assertFalse(account.is_verified)
        self.assertIsNone(account.phone_verified_at)
        self.assertTrue(Patient.objects.filter(pk=account.patient_id).exists())
        self.assertTrue(staff.check_password("StaffPassword!123"))


@override_settings(PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY, PORTAL_OTP_RESEND_SECONDS=0)
@override_settings(PORTAL_FACILITY_CODE="A01")
class ConcurrentOTPTests(TransactionTestCase):
    def test_only_one_redemption_succeeds(self):
        cache.clear()
        facility = Facility.objects.create(code="A01", name="Hospital", group_code="A01")
        set_module_enabled(facility, "portal", True)
        sms = CapturedSMS()
        with patch("apps.portal.otp.sms_provider", return_value=sms):
            start = APIClient().post(BASE + "register/", {"name": "Concurrent Patient", "sex": "F",
                "dob": "1990-01-01", "phone": "9800000001", "consent": True}, format="json")
        challenge = start.data["challenge_id"]
        barrier = Barrier(2)

        def verify():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return APIClient().post(BASE + "otp/verify/", {"challenge_id": challenge,
                    "purpose": "register", "code": sms.code}, format="json").status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: verify(), range(2))), [200, 400])
        self.assertEqual(PatientAccount.objects.count(), 1)
        self.assertEqual(Patient.objects.count(), 1)

    def test_link_ticket_cannot_be_redeemed_twice(self):
        cache.clear()
        facility = Facility.objects.create(code="A01", name="Hospital", group_code="A01")
        sync_rbac()
        set_module_enabled(facility, "portal", True)
        patient = register_patient(facility=facility, registered_by=None, data={
            "name": "Existing Patient", "sex": "F", "dob": date(1990, 1, 1),
            "contacts": [{"kind": "mobile", "value": "9800000001", "is_primary": True}],
        })
        user = get_user_model().objects.create_user(username="registrar")
        StaffProfile.objects.create(user=user, staff_code="REG1", full_name="Registrar", facility=facility)
        from django.contrib.auth.models import Group
        group = Group.objects.get(name="Front office")
        RolePermission.objects.create(group=group, permission=ModulePermission.objects.get(code="portal.recover_account"))
        RoleAssignment.objects.create(user=user, group=group, facility=facility, valid_from=timezone.localdate())
        staff = APIClient()
        staff.force_authenticate(user)
        ticket = staff.post(BASE + f"recovery/{patient.pk}/", {"phone": "9800000001",
            "reason": "identity_review", "in_person_verified": True}, format="json").data["recovery_ticket"]
        sms = CapturedSMS()
        with patch("apps.portal.otp.sms_provider", return_value=sms):
            challenge = APIClient().post(BASE + "link/", {"uhid": patient.uhid, "phone": "9800000001",
                "consent": True, "recovery_ticket": ticket}, format="json").data["challenge_id"]
        barrier = Barrier(2)

        def verify():
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                return APIClient().post(BASE + "otp/verify/", {"challenge_id": challenge,
                    "purpose": "link", "code": sms.code}, format="json").status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(lambda _: verify(), range(2))), [200, 400])
        self.assertEqual(PatientAccount.objects.count(), 1)
        self.assertEqual(Patient.objects.count(), 1)
