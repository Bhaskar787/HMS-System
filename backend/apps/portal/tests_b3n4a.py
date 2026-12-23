"""Portal lifecycle, consent retention and session boundary regressions."""
from datetime import date, timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.modules import set_module_enabled
from apps.core.models import FacilityModule, SecurityAuditEvent
from apps.identity.models import RoleAssignment, RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac
from apps.identity.tests_b3n2 import Fixture, PASSWORD
from apps.identity.sessions import issue_tokens
from apps.patients.models import Consent, Patient, PatientContact
from apps.patients.services import register_patient
from .models import PatientAccount
from .tests_helpers import CapturedSMS, OTP_TEST_KEY
from .patient_otp import verified_account_for_phone


@override_settings(PORTAL_FACILITY_CODE="B31", PORTAL_OTP_PROVIDER="",
    PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY, PORTAL_OTP_RESEND_SECONDS=0)
class PortalLifecycleTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        cache.clear()
        set_module_enabled(self.facility, "portal", True)
        self.patient_row = register_patient(facility=self.facility, registered_by=None, data={
            "name": "Synthetic consent patient", "sex": "F", "dob": date(1990, 1, 1),
            "contacts": [{"kind": "mobile", "value": "9800000001", "is_primary": True, "is_verified": True}],
        })
        from django.contrib.auth import get_user_model
        user = get_user_model().objects.create_user(username="synthetic-patient")
        self.account = PatientAccount.objects.create(user=user, patient=self.patient_row,
            phone="9800000001", is_verified=True, phone_verified_at=timezone.now(), consent_at=timezone.now())
        self.consent = Consent.objects.create(patient=self.patient_row, kind=Consent.Kind.PORTAL_LINK,
            text_version="1.0", granted_at=timezone.now())
        self.client.force_authenticate(self.admin)
        self.front = self.staff("front", "Front office")
        self.patient_row.created_by = self.front
        self.patient_row.save(update_fields=["created_by"])

    def status_url(self):
        return f"/api/v1/portal/patients/{self.patient_row.pk}/account-status/"

    def consent_url(self):
        return f"/api/v1/portal/patients/{self.patient_row.pk}/consents/"

    def account_url(self, action):
        return f"/api/v1/portal/accounts/{self.account.pk}/lifecycle/{action}/"

    def withdraw_url(self):
        return f"/api/v1/portal/consents/{self.consent.pk}/withdraw/"

    def apply(self, url, preview=None, **extra):
        if preview is None:
            response = self.client.get(url)
            self.assertEqual(response.status_code, 200, response.data)
            preview = response.data
        return self.client.post(url, {"confirmation": preview["confirmation"],
            "reason": "patient_request", "confirmed": True, "password": PASSWORD} | extra, format="json")

    def test_default_grants_and_customized_roles_preserved(self):
        for role, code in (("Hospital administrator", "portal.manage_account_status"),
                           ("Front office", "registration.manage_consent")):
            self.assertTrue(RolePermission.objects.filter(group__name=role, permission__code=code).exists())
        for role in ("Doctor", "Nurse", "Cashier / billing", "IT administrator"):
            self.assertFalse(RolePermission.objects.filter(group__name=role,
                permission__code__in=["portal.manage_account_status", "registration.manage_consent"]).exists())
        from django.contrib.auth.models import Group
        group = Group.objects.get(name="Front office")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.root)
        RolePermission.objects.filter(group=group, permission__code="registration.manage_consent").delete()
        sync_rbac()
        self.assertFalse(RolePermission.objects.filter(group=group, permission__code="registration.manage_consent").exists())

    def test_suspension_revokes_sessions_and_preserves_patient(self):
        token = str(issue_tokens(self.account.user, "patient").access_token)
        patient_client = APIClient(HTTP_X_FACILITY_CODE="B31")
        patient_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(patient_client.get("/api/v1/portal/me/").status_code, 200)
        self.assertEqual(self.apply(self.account_url("suspend")).status_code, 200)
        self.assertEqual(patient_client.get("/api/v1/portal/me/").status_code, 401)
        self.assertIsNone(verified_account_for_phone(self.account.phone))
        self.patient_row.refresh_from_db()
        self.assertEqual(self.patient_row.status, Patient.Status.ACTIVE)
        self.assertEqual(self.apply(self.account_url("restore")).status_code, 200)
        self.assertEqual(patient_client.get("/api/v1/portal/me/").status_code, 401)
        self.assertIsNotNone(verified_account_for_phone(self.account.phone))
        self.assertEqual(SecurityAuditEvent.objects.filter(action__in=[
            "portal.account.suspended", "portal.account.restored"]).count(), 2)

    def test_scope_and_permission_denials(self):
        for actor in (self.front, self.doctor, self.dept_admin):
            self.client.force_authenticate(actor)
            self.assertEqual(self.client.get(self.status_url()).status_code, 403)
            self.assertEqual(self.client.get(self.account_url("suspend")).status_code, 403)
        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_FACILITY_CODE="B32")
        self.assertEqual(self.client.get(self.status_url()).status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="MED")
        self.assertEqual(self.client.get(self.status_url()).status_code, 200)

    def test_confirmation_password_expiry_and_single_use(self):
        url = self.account_url("suspend")
        preview = self.client.get(url).data
        self.assertEqual(self.apply(url, preview, password="incorrect").status_code, 403)
        self.assertEqual(self.apply(url, preview, confirmed=False).status_code, 400)
        self.assertEqual(self.apply(url, preview).status_code, 200)
        self.assertIn(self.apply(url, preview).status_code, (409, 403))
        restore = self.client.get(self.account_url("restore")).data
        from apps.core.models import LifecycleConfirmation
        LifecycleConfirmation.objects.filter(consumed_at__isnull=True).update(expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(self.apply(self.account_url("restore"), restore).status_code, 409)

    def test_restore_rejects_unverified_and_restricted(self):
        self.assertEqual(self.apply(self.account_url("suspend")).status_code, 200)
        self.account.is_verified = False
        self.account.save(update_fields=["is_verified"])
        preview = self.client.get(self.account_url("restore")).data
        self.assertTrue(preview["blockers"])
        self.assertIsNone(preview["confirmation"])
        self.account.is_verified = True
        self.account.save(update_fields=["is_verified"])
        self.patient_row.is_restricted = True
        self.patient_row.save(update_fields=["is_restricted"])
        self.assertEqual(self.client.get(self.account_url("restore")).status_code, 403)

    def test_consent_withdrawal_blocks_portal_and_replacement_does_not_restore_account(self):
        token = str(issue_tokens(self.account.user, "patient").access_token)
        patient_client = APIClient(HTTP_X_FACILITY_CODE="B31")
        patient_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.client.force_authenticate(self.front)
        self.assertEqual(self.client.get(self.consent_url()).status_code, 200)
        self.assertEqual(self.apply(self.withdraw_url()).status_code, 200)
        self.consent.refresh_from_db()
        self.assertIsNotNone(self.consent.withdrawn_at)
        self.assertIsNone(verified_account_for_phone(self.account.phone))
        self.assertEqual(patient_client.get("/api/v1/portal/me/").status_code, 401)
        original = (self.consent.granted_at, self.consent.text_version)
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.apply(self.account_url("suspend")).status_code, 200)
        self.client.force_authenticate(self.front)
        response = self.client.post(self.consent_url(), {"kind": "portal_link", "attested": True}, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.consent.refresh_from_db()
        self.assertEqual(original, (self.consent.granted_at, self.consent.text_version))
        self.assertIsNone(verified_account_for_phone(self.account.phone))

    def test_treatment_withdrawal_does_not_block_portal(self):
        treatment = Consent.objects.create(patient=self.patient_row, kind=Consent.Kind.TREATMENT_AND_DATA,
            text_version="1.0", granted_at=timezone.now())
        self.client.force_authenticate(self.front)
        self.assertEqual(self.apply(f"/api/v1/portal/consents/{treatment.pk}/withdraw/").status_code, 200)
        self.assertIsNotNone(verified_account_for_phone(self.account.phone))
        self.assertEqual(self.client.post(self.consent_url(), {"kind": "treatment_and_data",
            "attested": False}, format="json").status_code, 400)

    def test_department_scope_and_privacy(self):
        scoped = self.staff("scoped-front", "Front office", self.dept)
        self.client.force_authenticate(scoped)
        self.assertEqual(self.client.get(self.consent_url()).status_code, 403)
        self.client.force_authenticate(self.front)
        self.assertEqual(self.client.get(self.consent_url()).status_code, 200)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="SURG")
        self.client.force_authenticate(scoped)
        self.assertEqual(self.client.get(self.consent_url()).status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31")
        self.client.force_authenticate(self.front)
        self.patient_row.is_restricted = True
        self.patient_row.save(update_fields=["is_restricted"])
        self.assertEqual(self.client.get(self.consent_url()).status_code, 403)
        self.assertEqual(self.client.get(self.withdraw_url()).status_code, 403)

    def test_module_and_revoked_role_deny(self):
        FacilityModule.objects.filter(facility=self.facility, module_id="portal").update(is_enabled=False)
        self.assertEqual(self.client.get(self.status_url()).status_code, 403)
        FacilityModule.objects.filter(facility=self.facility, module_id="portal").update(is_enabled=True)
        assignment = RoleAssignment.objects.get(user=self.admin)
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        self.assertEqual(self.client.get(self.status_url()).status_code, 403)

    def test_pre_suspend_otp_cannot_complete_after_restore(self):
        sms = CapturedSMS()
        public = APIClient(HTTP_X_FACILITY_CODE="B31")
        with patch("apps.portal.otp.sms_provider", return_value=sms):
            response = public.post("/api/v1/portal/login/", {"phone": self.account.phone}, format="json")
        self.assertEqual(response.status_code, 202)
        self.assertEqual(self.apply(self.account_url("suspend")).status_code, 200)
        self.assertEqual(self.apply(self.account_url("restore")).status_code, 200)
        result = public.post("/api/v1/portal/otp/verify/", {"challenge_id": response.data["challenge_id"],
            "purpose": "login", "code": sms.code}, format="json")
        self.assertEqual(result.status_code, 400)

    def test_missing_portal_link_preserves_legacy_behavior(self):
        other = register_patient(facility=self.facility, registered_by=None, data={
            "name": "Synthetic other", "sex": "M", "dob": date(1991, 1, 1)})
        from .lifecycle_services import consent_allows_portal
        self.assertTrue(consent_allows_portal(other.pk))
        self.client.force_authenticate(self.front)
        self.assertEqual(self.apply(self.withdraw_url()).status_code, 200)
        self.assertFalse(consent_allows_portal(self.patient_row.pk))

    def test_synthetic_provenance_is_preserved_and_cannot_become_real(self):
        from .local_sms import LOCAL_PROVIDER
        from .models import SyntheticPortalProvenance
        from .otp import keyed
        self.account.is_verified = False
        self.account.phone_verified_at = None
        self.account.save(update_fields=["is_verified", "phone_verified_at"])
        contact = PatientContact.objects.get(patient=self.patient_row, kind="mobile")
        contact.is_verified = False
        contact.save(update_fields=["is_verified"])
        marker = SyntheticPortalProvenance.objects.create(account=self.account,
            phone_digest=keyed("synthetic-provenance", self.account.phone))
        with self.settings(PORTAL_OTP_PROVIDER=LOCAL_PROVIDER, PORTAL_DEV_OTP_PHONES=[self.account.phone]), \
                patch("apps.portal.patient_otp.local_otp_configuration_valid", return_value=True):
            self.assertEqual(self.apply(self.account_url("suspend")).status_code, 200)
            self.assertEqual(self.apply(self.account_url("restore")).status_code, 200)
            self.assertIsNotNone(verified_account_for_phone(self.account.phone))
        marker.refresh_from_db()
        self.account.refresh_from_db()
        self.assertFalse(self.account.is_verified)
        self.assertIsNone(self.account.phone_verified_at)
        self.assertIsNone(verified_account_for_phone(self.account.phone))

    def test_staff_jwt_and_patient_audiences_are_separate(self):
        staff = APIClient(HTTP_X_FACILITY_CODE="B31")
        token = str(issue_tokens(self.admin, "staff").access_token)
        staff.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(staff.get(self.status_url()).status_code, 200)
        self.assertEqual(staff.get(self.account_url("suspend")).status_code, 200)
        patient = APIClient(HTTP_X_FACILITY_CODE="B31")
        token = str(issue_tokens(self.account.user, "patient").access_token)
        patient.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(patient.get(self.status_url()).status_code, 401)

    def test_refresh_rejected_after_consent_withdrawal(self):
        refresh = str(issue_tokens(self.account.user, "patient"))
        self.client.force_authenticate(self.front)
        self.assertEqual(self.apply(self.withdraw_url()).status_code, 200)
        public = APIClient(HTTP_X_FACILITY_CODE="B31")
        response = public.post("/api/v1/auth/refresh/", {"refresh": refresh}, format="json")
        self.assertIn(response.status_code, (401, 403))


@override_settings(PORTAL_FACILITY_CODE="B31", PORTAL_OTP_PROVIDER="",
                   PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY)
class ConcurrentPortalLifecycleTests(Fixture, TransactionTestCase):
    def test_confirmation_can_only_be_consumed_once(self):
        from concurrent.futures import ThreadPoolExecutor
        from threading import Barrier
        from django.contrib.auth import get_user_model
        from django.db import close_old_connections
        set_module_enabled(self.facility, "portal", True)
        patient = self.patient()
        user = get_user_model().objects.create_user(username="concurrent-patient")
        account = PatientAccount.objects.create(user=user, patient=patient, phone="9800000009", consent_at=timezone.now())
        url = f"/api/v1/portal/accounts/{account.pk}/lifecycle/suspend/"
        self.client.force_authenticate(self.admin)
        preview = self.client.get(url)
        self.assertEqual(preview.status_code, 200, preview.data)
        body = {"confirmation": preview.data["confirmation"], "reason": "patient_request",
                "confirmed": True, "password": PASSWORD}
        barrier = Barrier(2)

        def submit(_):
            close_old_connections()
            try:
                client = APIClient(HTTP_X_FACILITY_CODE="B31")
                client.force_authenticate(self.admin)
                barrier.wait(timeout=10)
                return client.post(url, body, format="json").status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(submit, range(2))), [200, 409])
        self.assertEqual(SecurityAuditEvent.objects.filter(
            action="portal.account.suspended", resource_id=str(account.pk)).count(), 1)
