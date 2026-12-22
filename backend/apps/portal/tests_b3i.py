"""Exercise assisted recovery with real JWT audience validation."""
from datetime import date, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Facility, SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.identity.models import ModulePermission, RoleAssignment, RolePermission, StaffProfile
from apps.identity.rbac import sync_rbac
from apps.identity.sessions import issue_tokens
from .models import AssistedVerification
from .tests_helpers import CapturedSMS, make_verified_account


@override_settings(PORTAL_FACILITY_CODE="A01", PORTAL_OTP_HMAC_KEY="test-only-hmac-key-for-b3i-regression-tests",
                   PORTAL_OTP_RESEND_SECONDS=0)
class RecoveryJWTTests(TestCase):
    def setUp(self):
        cache.clear()
        self.facility = Facility.objects.create(code="A01", name="Synthetic", group_code="A01")
        sync_rbac()
        set_module_enabled(self.facility, "portal", True)
        self.account = make_verified_account(name="Synthetic Legacy", sex="F", dob=date(1990, 1, 1), phone="9800000061")
        self.account.phone_verified_at = None
        self.account.save(update_fields=["phone_verified_at"])
        self.staff = get_user_model().objects.create_user(username="synthetic-registrar")
        StaffProfile.objects.create(user=self.staff, staff_code="REG", full_name="Synthetic Registrar", facility=self.facility)
        group = Group.objects.create(name="Synthetic recovery registrar")
        for code in ("registration.read", "registration.write", "portal.read", "portal.recover_account"):
            RolePermission.objects.create(group=group, permission=ModulePermission.objects.get(code=code))
        RoleAssignment.objects.create(user=self.staff, group=group, facility=self.facility, valid_from=timezone.localdate())
        self.client = APIClient()
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + str(issue_tokens(self.staff, "staff").access_token),
                                HTTP_X_FACILITY_CODE="A01")
        self.endpoint = f"/api/v1/portal/recovery/{self.account.patient_id}/"
        self.body = {"phone": self.account.phone, "reason": "legacy_account", "in_person_verified": True}
        self.sms = CapturedSMS()
        self.patch = patch("apps.portal.otp.sms_provider", return_value=self.sms)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def ticket(self):
        response = self.client.post(self.endpoint, self.body, format="json")
        self.assertEqual(response.status_code, 201)
        return response.data["recovery_ticket"]

    def link(self, ticket):
        return self.client.post("/api/v1/portal/link/", {"uhid": self.account.patient.uhid,
            "phone": self.account.phone, "consent": True, "recovery_ticket": ticket}, format="json")

    def test_staff_jwt_only_on_recovery_and_ticket_single_use(self):
        ticket = self.ticket()
        self.assertEqual(self.client.get("/api/v1/portal/me/").status_code, 401)
        self.assertEqual(self.link(ticket).status_code, 202)
        # Start a fresh challenge with the same ticket; only the latest may be redeemed.
        response = self.link(ticket)
        self.assertEqual(response.status_code, 202)
        verified = self.client.post("/api/v1/portal/otp/verify/", {"challenge_id": response.data["challenge_id"],
            "purpose": "link", "code": self.sms.code}, format="json")
        self.assertEqual(verified.status_code, 200)
        count = len(self.sms.messages)
        self.assertEqual(self.link(ticket).status_code, 202)
        self.assertEqual(len(self.sms.messages), count)
        self.assertIsNotNone(AssistedVerification.objects.get().consumed_at)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="portal.recovery.authorized",
            actor=self.staff, facility=self.facility).exists())
        patient_token = str(issue_tokens(self.account.user, "patient").access_token)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer " + patient_token, HTTP_X_FACILITY_CODE="A01")
        self.assertEqual(self.client.post(self.endpoint, self.body, format="json").status_code, 401)

    def test_expired_ticket_does_not_deliver_otp(self):
        ticket = self.ticket()
        AssistedVerification.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.link(ticket).status_code, 202)
        self.assertFalse(self.sms.messages)

    def test_module_switch_blocks_recovery_until_enabled(self):
        set_module_enabled(self.facility, "portal", False)
        self.assertEqual(self.client.post(self.endpoint, self.body, format="json").status_code, 403)
        set_module_enabled(self.facility, "portal", True)
        self.assertEqual(self.client.post(self.endpoint, self.body, format="json").status_code, 201)
