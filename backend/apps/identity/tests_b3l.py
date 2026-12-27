"""Staff email onboarding security regressions. Run on disposable PostgreSQL."""
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.core.cache import cache
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Facility, SecurityAuditEvent
from .models import StaffEmailDelivery, StaffProfile, User
from .rbac import sync_rbac
from .sessions import issue_password_credential


@override_settings(STAFF_EMAIL_FROM="hms@example.test", STAFF_LOGIN_URL="http://127.0.0.1:5173/login",
    HMS_ENVIRONMENT="development", DEBUG=True, STAFF_RESEND_COOLDOWN_SECONDS=0)
class StaffEmailTests(TestCase):
    def setUp(self):
        cache.clear()
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Synthetic", group_code="A01")
        self.admin = User.objects.create_superuser(username="system", email="system@example.test", password="Admin!Test92841")
        from django.contrib.auth.models import Group
        from django.utils import timezone
        from apps.identity.models import RoleAssignment, StaffProfile
        StaffProfile.objects.create(user=self.admin, staff_code="SYSTEM", full_name="System", facility=self.facility)
        RoleAssignment.objects.create(user=self.admin, group=Group.objects.get(name="Hospital administrator"),
                                      facility=self.facility, valid_from=timezone.localdate())
        self.client = APIClient(HTTP_X_FACILITY_CODE="A01")
        self.client.force_authenticate(self.admin)
        self.messages = []
        self.delivery = patch("apps.identity.staff_email.deliver_message", side_effect=self.capture)
        self.delivery.start()
        self.addCleanup(lambda: self.delivery.stop())

    def capture(self, delivery_id, recipient, subject, body, html_body):
        self.messages.append(body)
        self.last_html = html_body

    def create(self, code="S01", username="staff1"):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post("/api/v1/staff/accounts/", {
                "staff_code": code, "username": username, "email": username + "@example.test",
                "email_confirmed": True, "full_name": "Synthetic Staff", "role": "Nurse",
            }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertNotIn("setup_token", response.data)
        return response

    def invitation(self):
        return re.search(r"Temporary code: ([0-9]{8})\b", self.messages[-1]).group(1)

    def exchange(self, credential):
        self.client.force_authenticate(None)
        return self.client.post("/api/v1/auth/login/", {"username": "staff1", "password": credential}, format="json")

    def test_invitation_exchange_is_scoped_and_single_use(self):
        self.create()
        credential = self.invitation()
        self.assertRegex(credential, r"^[0-9]{8}$")
        self.assertIn("Your staff account is ready", self.last_html)
        self.assertIn(credential, self.last_html)
        self.assertIn('href="http://127.0.0.1:5173/login"', self.last_html)
        result = self.exchange(credential)
        self.assertEqual(result.status_code, 200, result.data)
        self.assertNotIn("access", result.data)
        self.assertNotIn("refresh", result.data)
        authorization = result.data["setup_authorization"]
        self.assertEqual(self.exchange(credential).status_code, 401)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)

        data = {"token": authorization, "password": "New!SecurePassword9284"}
        self.assertEqual(self.client.post("/api/v1/auth/password/setup/", data, format="json").status_code, 204)
        self.assertEqual(self.client.post("/api/v1/auth/password/setup/", data, format="json").status_code, 401)
        self.assertEqual(self.exchange("New!SecurePassword9284").status_code, 200)
        self.assertFalse(any(credential in str(e.metadata) for e in SecurityAuditEvent.objects.all()))

    def test_expiry_reissue_and_attempt_limit(self):
        self.create()
        first = self.invitation()
        self.client.force_authenticate(self.admin)
        with self.captureOnCommitCallbacks(execute=True):
            response = self.client.post("/api/v1/staff/accounts/S01/setup-link/",
                                        {"email_confirmed": True}, format="json")
        self.assertEqual(response.status_code, 200)
        second = self.invitation()
        self.assertNotEqual(first, second)
        self.assertEqual(self.exchange(first).status_code, 401)
        User.objects.filter(username="staff1").update(credential_expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.exchange(second).status_code, 401)

    def test_failure_does_not_duplicate_account_and_reset_requires_verification(self):
        self.delivery.stop()
        with patch("apps.identity.staff_email.deliver_message", side_effect=RuntimeError()):
            self.create()
        self.assertEqual(StaffEmailDelivery.objects.get().status, "failed")
        self.assertEqual(User.objects.filter(username="staff1").count(), 1)
        self.assertEqual(self.client.post("/api/v1/staff/accounts/S01/password-reset-link/",
            {"email_confirmed": True}, format="json").status_code, 400)

    def test_short_code_is_account_bound_and_locks_after_failed_attempts(self):
        self.create()
        code = self.invitation()
        user = User.objects.get(username="staff1")
        from .sessions import invitation_hash
        self.assertEqual(user.credential_digest, invitation_hash(user.pk, code))
        self.assertNotEqual(user.credential_digest, invitation_hash(user.pk + 1, code))
        wrong = "00000000" if code != "00000000" else "11111111"
        for _ in range(5):
            self.assertEqual(self.exchange(wrong).status_code, 401)
        self.assertEqual(self.exchange(code).status_code, 401)

    def test_setup_can_start_scoped_staff_session_once(self):
        self.create()
        authorization = self.exchange(self.invitation()).data["setup_authorization"]
        payload = {"token": authorization, "password": "New!SecurePassword9284", "sign_in": True}
        result = self.client.post("/api/v1/auth/password/setup/", payload, format="json")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.data["facility"], "A01")
        self.assertEqual(result["Cache-Control"], "no-store")
        self.assertEqual(self.client.post("/api/v1/auth/password/setup/", payload, format="json").status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + result.data["access"])
        profile = self.client.get("/api/v1/auth/me/")
        self.assertEqual(profile.status_code, 200)
        self.assertEqual(profile.data["facility"], "A01")
        self.assertEqual([role["role"] for role in profile.data["roles"]], ["Nurse"])

    @override_settings(STAFF_RESEND_COOLDOWN_SECONDS=60)
    def test_resend_reports_remaining_cooldown(self):
        self.create()
        response = self.client.post("/api/v1/staff/accounts/S01/setup-link/",
                                    {"email_confirmed": True}, format="json")
        self.assertEqual(response.status_code, 429)
        self.assertGreater(response.data["retry_after"], 0)
        self.assertLessEqual(response.data["retry_after"], 60)
        rows = self.client.get("/api/v1/staff/accounts/").data
        self.assertIsNotNone(next(row for row in rows if row["staff_code"] == "S01")["resend_available_at"])
        StaffEmailDelivery.objects.update(created_at=timezone.now() - timedelta(seconds=61))
        with self.captureOnCommitCallbacks(execute=True):
            retry = self.client.post("/api/v1/staff/accounts/S01/setup-link/",
                                     {"email_confirmed": True}, format="json")
        self.assertEqual(retry.status_code, 200)

    def test_reset_revokes_sessions_and_requires_identity_confirmation(self):
        self.create()
        authorization = self.exchange(self.invitation()).data["setup_authorization"]
        self.client.post("/api/v1/auth/password/setup/",
            {"token": authorization, "password": "New!SecurePassword9284"}, format="json")
        login = self.exchange("New!SecurePassword9284")
        self.client.force_authenticate(self.admin)
        url = "/api/v1/staff/accounts/S01/password-reset-link/"
        self.assertEqual(self.client.post(url, {"email_confirmed": True}, format="json").status_code, 400)
        with self.captureOnCommitCallbacks(execute=True):
            result = self.client.post(url, {"email_confirmed": True, "identity_verified": True}, format="json")
        self.assertEqual(result.status_code, 200)
        self.assertNotIn("setup_token", result.data)
        self.client.force_authenticate(None)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + login.data["access"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)


class InvitationConcurrencyTests(TransactionTestCase):
    def test_only_one_concurrent_invitation_exchange_succeeds(self):
        cache.clear()
        facility = Facility.objects.create(code="A01", name="Synthetic", group_code="A01")
        user = User.objects.create_user(username="concurrent-staff", password=None, must_change_password=True)
        StaffProfile.objects.create(staff_code="S01", user=user, full_name="Synthetic Staff", facility=facility)
        token = issue_password_credential(user, "invite")
        barrier = Barrier(2)

        def exchange():
            close_old_connections()
            try:
                client = APIClient()
                barrier.wait(timeout=10)
                return client.post("/api/v1/auth/login/", {
                    "username": "concurrent-staff", "password": token
                }, format="json").status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: exchange(), range(2)))
        self.assertEqual(sorted(results), [200, 401])
