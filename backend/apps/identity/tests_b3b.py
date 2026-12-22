from django.test import override_settings
"""Authentication lifecycle and account-boundary regressions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier
from unittest.mock import patch

from django.core.cache import cache
from django.db import close_old_connections
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient, APITestCase

from apps.core.models import Facility, SecurityAuditEvent
from apps.portal.models import PatientAccount
from apps.portal.tests_helpers import make_verified_account
from .models import StaffProfile, User
from .sessions import issue_password_credential

PASSWORD = "Example!Password4826"
NEW_PASSWORD = "Changed!Password7391"


@override_settings(PORTAL_FACILITY_CODE="A01")
class AuthenticationLifecycleTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.facility = Facility.objects.create(code="A01", name="Test", group_code="A01")
        self.user = User.objects.create_user(username="staff", password=PASSWORD)
        self.staff = StaffProfile.objects.create(staff_code="S01", user=self.user,
            full_name="Test staff", facility=self.facility)

    def login(self):
        return self.client.post("/api/v1/auth/login/", {"username": "staff", "password": PASSWORD}, format="json")

    def bearer(self, token):
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")

    def redeem(self, token, password=NEW_PASSWORD):
        return self.client.post("/api/v1/auth/password/setup/", {"token": token, "password": password}, format="json")

    def test_setup_is_single_use_and_latest_link_wins(self):
        self.user.must_change_password = True
        self.user.save(update_fields=["must_change_password"])
        first = issue_password_credential(self.user, "setup")
        second = issue_password_credential(self.user, "reset")
        self.assertEqual(self.redeem(first).status_code, 401)
        self.assertEqual(self.redeem(second).status_code, 204)
        self.assertEqual(self.redeem(second).status_code, 401)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertIsNone(self.user.credential_digest)

    def test_expired_link_and_wrong_purpose_are_rejected(self):
        self.user.must_change_password = True
        self.user.save(update_fields=["must_change_password"])
        token = issue_password_credential(self.user, "setup")
        User.objects.filter(pk=self.user.pk).update(credential_expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.redeem(token).status_code, 401)
        self.assertEqual(self.redeem(token.replace("setup.", "reset.")).status_code, 401)

    def test_password_validation_does_not_consume_link(self):
        self.user.must_change_password = True
        self.user.save(update_fields=["must_change_password"])
        token = issue_password_credential(self.user, "setup")
        self.assertEqual(self.redeem(token, "123").status_code, 400)
        self.assertEqual(self.redeem(token).status_code, 204)

    def test_pending_password_only_allows_me_and_change(self):
        self.user.must_change_password = True
        self.user.save(update_fields=["must_change_password"])
        login = self.login()
        self.assertEqual(login.status_code, 200)
        self.bearer(login.data["access"])
        self.assertTrue(self.client.get("/api/v1/auth/me/").data["must_change_password"])
        self.assertEqual(self.client.get("/api/v1/patients/search/").status_code, 403)
        self.assertEqual(self.client.get("/api/v1/modules/").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/auth/password/change/", {
            "current_password": PASSWORD, "new_password": NEW_PASSWORD}, format="json").status_code, 204)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": login.data["refresh"]}).status_code, 401)

    def test_password_change_revokes_existing_access_and_refresh(self):
        login = self.login()
        self.bearer(login.data["access"])
        response = self.client.post("/api/v1/auth/password/change/", {
            "current_password": PASSWORD, "new_password": NEW_PASSWORD}, format="json")
        self.assertEqual(response.status_code, 204)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": login.data["refresh"]}).status_code, 401)

    def test_suspension_and_reactivation_do_not_restore_tokens(self):
        login = self.login()
        self.bearer(login.data["access"])
        self.staff.status = StaffProfile.Status.ON_LEAVE
        self.staff.save(update_fields=["status"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.staff.status = StaffProfile.Status.ACTIVE
        self.staff.save(update_fields=["status"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.client.credentials()
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": login.data["refresh"]}).status_code, 401)

    def test_user_deactivation_and_reactivation_revoke(self):
        login = self.login()
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.user.is_active = True
        self.user.save(update_fields=["is_active"])
        self.bearer(login.data["access"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)

    def test_logout_revokes_access_and_refresh(self):
        login = self.login()
        self.assertEqual(self.client.post("/api/v1/auth/logout/", {"refresh": login.data["refresh"]}).status_code, 200)
        self.bearer(login.data["access"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.client.credentials()
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": login.data["refresh"]}).status_code, 401)

    def test_rotation_preserves_audience_and_rejects_replay(self):
        login = self.login()
        rotated = self.client.post("/api/v1/auth/refresh/", {"refresh": login.data["refresh"]})
        self.assertEqual(rotated.status_code, 200)
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": login.data["refresh"]}).status_code, 401)
        self.bearer(rotated.data["access"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/portal/me/").status_code, 401)

    def test_patient_and_staff_boundaries_and_patient_deactivation(self):
        account = make_verified_account(name="Test Patient", sex="M", dob=date(1990, 1, 1), phone="9800000001")
        from .sessions import issue_tokens
        refresh = issue_tokens(account.user, "patient")
        patient_tokens = {"access": str(refresh.access_token), "refresh": str(refresh)}
        self.bearer(patient_tokens["access"])
        self.assertEqual(self.client.get("/api/v1/portal/me/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        account.is_active = False
        account.save(update_fields=["is_active"])
        account.is_active = True
        account.save(update_fields=["is_active"])
        self.assertEqual(self.client.get("/api/v1/portal/me/").status_code, 401)
        self.client.credentials()
        self.assertEqual(self.client.post("/api/v1/auth/refresh/", {"refresh": patient_tokens["refresh"]}).status_code, 401)
        self.assertEqual(self.client.post("/api/v1/auth/login/", {
            "username": account.user.username, "password": PASSWORD}, format="json").status_code, 401)
        staff = self.login()
        self.bearer(staff.data["access"])
        self.assertEqual(self.client.get("/api/v1/portal/me/").status_code, 401)

    def test_admin_revocation_obeys_delegation_and_audits(self):
        from django.contrib.auth.models import Group
        from .models import RoleAssignment
        from .rbac import sync_rbac
        sync_rbac()
        admin = User.objects.create_user(username="admin", password=PASSWORD)
        StaffProfile.objects.create(staff_code="A01", user=admin, full_name="Admin", facility=self.facility)
        RoleAssignment.objects.create(user=admin, group=Group.objects.get(name="Hospital administrator"),
            facility=self.facility, valid_from=timezone.localdate())
        login = self.login()
        self.bearer(login.data["access"])
        self.assertEqual(self.client.post("/api/v1/staff/accounts/S01/revoke-sessions/").status_code, 403)
        self.client.credentials()
        self.client.force_authenticate(admin)
        self.client.defaults["HTTP_X_FACILITY_CODE"] = "A01"
        self.assertEqual(self.client.post("/api/v1/staff/accounts/S01/revoke-sessions/").status_code, 204)
        self.client.force_authenticate(None)
        self.bearer(login.data["access"])
        self.assertEqual(self.client.get("/api/v1/auth/me/").status_code, 401)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="auth.session.revoked").exists())

    def test_setup_throttles(self):
        from .throttling import PasswordCredentialThrottle
        with patch.object(PasswordCredentialThrottle, "THROTTLE_RATES", {"password_credential": "2/min"}):
            self.assertEqual(self.redeem("invalid").status_code, 401)
            self.assertEqual(self.redeem("invalid").status_code, 401)
            self.assertEqual(self.redeem("invalid").status_code, 429)


class ConcurrentCredentialTests(TransactionTestCase):
    def test_only_one_concurrent_redemption_succeeds(self):
        cache.clear()
        facility = Facility.objects.create(code="A01", name="Test", group_code="A01")
        user = User.objects.create_user(username="staff", password=PASSWORD, must_change_password=True)
        StaffProfile.objects.create(staff_code="S01", user=user, full_name="Staff", facility=facility)
        token = issue_password_credential(user, "setup")
        barrier = Barrier(2)

        def redeem():
            close_old_connections()
            try:
                client = APIClient()
                barrier.wait(timeout=10)
                return client.post("/api/v1/auth/password/setup/", {
                    "token": token, "password": NEW_PASSWORD}, format="json").status_code
            finally:
                close_old_connections()

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: redeem(), range(2)))
        self.assertEqual(sorted(results), [204, 401])
