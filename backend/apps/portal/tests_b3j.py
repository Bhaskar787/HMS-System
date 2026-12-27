"""Local outbox isolation and real OTP lifecycle regressions."""
import io
import os
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.models import Facility, SecurityAuditEvent
from apps.core.modules import set_module_enabled
from .local_sms import (LOCAL_PROVIDER, LocalDevelopmentSMSProvider, local_otp_configuration_valid,
                        private_outbox, retrieve_local_code)
from .models import OTPChallenge, PatientAccount
from .sms import DeliveryUnavailable, sms_provider
from .tests_helpers import OTP_TEST_KEY


class LocalConfigurationTests(SimpleTestCase):
    def test_only_explicit_isolated_loopback_development_is_accepted(self):
        config = SimpleNamespace(HMS_ENVIRONMENT="development", DEBUG=True, PORTAL_DEV_OTP_ISOLATED=True,
            DATABASES={"default": {"ENGINE": "django.db.backends.postgresql",
                "HOST": "127.0.0.1", "NAME": "hms_otp_dev_test"}},
            ALLOWED_HOSTS=["localhost", "127.0.0.1"], PORTAL_DEV_OTP_PHONES=["9800000001"],
            PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY, PORTAL_DEV_OTP_OUTBOX="/private/tmp/example")
        with patch("apps.portal.local_sms.settings", config):
            self.assertTrue(local_otp_configuration_valid())
            for field, value in (("HMS_ENVIRONMENT", "production"), ("DEBUG", False),
                    ("PORTAL_DEV_OTP_ISOLATED", False), ("ALLOWED_HOSTS", ["*"]),
                    ("PORTAL_DEV_OTP_PHONES", ["9812345678"]), ("PORTAL_OTP_HMAC_KEY", "")):
                with self.subTest(field=field):
                    old = getattr(config, field)
                    setattr(config, field, value)
                    self.assertFalse(local_otp_configuration_valid())
                    setattr(config, field, old)
            for key, value in (("HOST", "db.example"), ("NAME", "hms_db"),
                               ("ENGINE", "django.db.backends.sqlite3")):
                with self.subTest(key=key):
                    old = config.DATABASES["default"][key]
                    config.DATABASES["default"][key] = value
                    self.assertFalse(local_otp_configuration_valid())
                    config.DATABASES["default"][key] = old

    @override_settings(HMS_ENVIRONMENT="production", DEBUG=True, PORTAL_DEV_OTP_ISOLATED=True,
                       PORTAL_OTP_PROVIDER=LOCAL_PROVIDER, PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY)
    def test_production_rejects_local_provider_and_deploy_check(self):
        from .checks import portal_deployment_checks
        with self.assertRaises(DeliveryUnavailable):
            sms_provider()
        self.assertIn("portal.E002", {item.id for item in portal_deployment_checks(None)})


@override_settings(HMS_ENVIRONMENT="development", DEBUG=True, PORTAL_DEV_OTP_ISOLATED=True,
    PORTAL_DEV_OTP_PHONES=["9800000001"], PORTAL_OTP_PROVIDER=LOCAL_PROVIDER,
    PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY, PORTAL_OTP_RESEND_SECONDS=0, PORTAL_FACILITY_CODE="A01",
    ALLOWED_HOSTS=["localhost", "127.0.0.1"])
class LocalDeliveryTests(TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name).resolve()
        self.enterContext(self.settings(PORTAL_DEV_OTP_OUTBOX=str(self.path)))
        # The full test suite may use a differently named disposable database.
        # The database isolation gate itself is covered by LocalConfigurationTests.
        self.enterContext(patch("apps.portal.local_sms.local_otp_configuration_valid", return_value=True))
        facility = Facility.objects.create(code="A01", name="Synthetic", group_code="A01")
        set_module_enabled(facility, "portal", True)
        self.client = APIClient(HTTP_HOST="localhost")
        self.data = {"name": "Synthetic Test", "sex": "F", "dob": "1990-01-01",
                     "phone": "9800000001", "consent": True}

    def register(self, **extra):
        return self.client.post("/api/v1/portal/register/", self.data, format="json", **extra)

    def verify(self, challenge, code, **extra):
        return self.client.post("/api/v1/portal/otp/verify/",
            {"challenge_id": challenge, "purpose": "register", "code": code}, format="json", **extra)

    def test_private_delivery_verification_and_single_use(self):
        response = self.register()
        self.assertEqual(response.status_code, 202)
        files = list(self.path.glob("*.otp"))
        self.assertEqual(len(files), 1)
        self.assertEqual(os.stat(files[0]).st_mode & 0o777, 0o600)
        encrypted = files[0].read_bytes()
        code = retrieve_local_code("9800000001")
        self.assertTrue(code.encode() not in encrypted)
        self.assertTrue(code not in response.content.decode())
        self.assertFalse(any(code in str(event.metadata) for event in SecurityAuditEvent.objects.all()))
        with self.assertRaises(DeliveryUnavailable):
            retrieve_local_code("9800000001")
        challenge = response.data["challenge_id"]
        wrong = f"{(int(code) + 1) % 1000000:06d}"
        self.assertEqual(self.verify(challenge, wrong).status_code, 400)
        self.assertEqual(self.verify(challenge, code).status_code, 200)
        self.assertEqual(self.verify(challenge, code).status_code, 400)
        self.assertEqual(PatientAccount.objects.count(), 1)

    def test_unauthorized_phone_remote_host_and_remote_address_are_blocked(self):
        self.data["phone"] = "9800000002"
        self.assertEqual(self.register().status_code, 503)
        self.data["phone"] = "9800000001"
        self.assertEqual(self.register(REMOTE_ADDR="192.0.2.1").status_code, 503)
        self.assertEqual(self.register(HTTP_HOST="example.com").status_code, 400)
        self.assertFalse(OTPChallenge.objects.exists())
        self.assertFalse(list(self.path.iterdir()))
        with self.assertRaises(DeliveryUnavailable):
            LocalDevelopmentSMSProvider().send_code("9800000002", "123456")
        with self.assertRaises(DeliveryUnavailable):
            retrieve_local_code("9800000002")

    def test_remote_verification_cannot_use_local_challenge(self):
        response = self.register()
        code = retrieve_local_code("9800000001")
        self.assertEqual(self.verify(response.data["challenge_id"], code, REMOTE_ADDR="192.0.2.1").status_code, 503)
        self.assertFalse(PatientAccount.objects.exists())

    def test_expiry_permissions_and_symlinks_fail_closed(self):
        self.register()
        with patch("apps.portal.local_sms.time.time", return_value=time.time() + 121):
            with self.assertRaises(DeliveryUnavailable):
                retrieve_local_code("9800000001")
        self.assertFalse(list(self.path.glob("*.otp")))
        os.chmod(self.path, 0o755)
        with self.assertRaises(DeliveryUnavailable):
            with private_outbox():
                pass
        os.chmod(self.path, 0o700)
        link = self.path / "link"
        link.symlink_to(self.path, target_is_directory=True)
        with self.settings(PORTAL_DEV_OTP_OUTBOX=str(link)):
            with self.assertRaises(DeliveryUnavailable):
                with private_outbox():
                    pass

    def test_command_requires_terminal(self):
        with patch("sys.stdout.isatty", return_value=False), self.assertRaises(CommandError):
            call_command("retrieve_local_otp", phone="9800000001", stdout=io.StringIO())

    def test_terminal_command_consumes_entry(self):
        self.assertEqual(self.register().status_code, 202)
        output = io.StringIO()
        with patch("sys.stdout.isatty", return_value=True):
            call_command("retrieve_local_otp", phone="9800000001", stdout=output)
            with self.assertRaises(CommandError):
                call_command("retrieve_local_otp", phone="9800000001", stdout=io.StringIO())
        self.assertTrue(output.getvalue().strip().isdigit())
        self.assertEqual(len(output.getvalue().strip()), 6)
