"""Local synthetic provenance and named development database boundaries."""
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.test import APIClient

from apps.core.models import Facility
from apps.core.modules import set_module_enabled
from apps.patients.models import PatientContact
from .local_sms import LOCAL_PROVIDER, local_otp_configuration_valid, retrieve_local_code
from .models import PatientAccount, SyntheticPortalProvenance
from .tests_helpers import OTP_TEST_KEY, make_verified_account


class NamedDatabaseTests(SimpleTestCase):
    def test_explicit_named_database_and_isolated_compatibility(self):
        config = SimpleNamespace(HMS_ENVIRONMENT="development", DEBUG=True,
            PORTAL_DEV_OTP_ISOLATED=False, PORTAL_DEV_OTP_ALLOW_HMS_DB=False,
            DATABASES={"default": {"ENGINE": "django.db.backends.postgresql",
                "HOST": "127.0.0.1", "PORT": "5433", "NAME": "hms_db"}},
            ALLOWED_HOSTS=["localhost", "127.0.0.1"],
            PORTAL_DEV_OTP_PHONES=[f"980000000{i}" for i in range(1, 6)],
            PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY, PORTAL_DEV_OTP_OUTBOX="/private/tmp/example")
        with patch("apps.portal.local_sms.settings", config):
            self.assertFalse(local_otp_configuration_valid())
            config.PORTAL_DEV_OTP_ALLOW_HMS_DB = True
            self.assertTrue(local_otp_configuration_valid())
            for field, value in (("HMS_ENVIRONMENT", "production"), ("DEBUG", False)):
                old = getattr(config, field)
                setattr(config, field, value)
                self.assertFalse(local_otp_configuration_valid())
                setattr(config, field, old)
            db = config.DATABASES["default"]
            for field, value in (("NAME", "other_db"), ("HOST", "remote.example"), ("PORT", "5432")):
                old = db[field]
                db[field] = value
                self.assertFalse(local_otp_configuration_valid())
                db[field] = old
            db["OPTIONS"] = {"host": "remote.example"}
            self.assertFalse(local_otp_configuration_valid())
            del db["OPTIONS"]
            config.PORTAL_DEV_OTP_ALLOW_HMS_DB = False
            config.PORTAL_DEV_OTP_ISOLATED = True
            db["NAME"] = "hms_otp_dev_test"
            self.assertTrue(local_otp_configuration_valid())


@override_settings(HMS_ENVIRONMENT="development", DEBUG=True, PORTAL_DEV_OTP_ALLOW_HMS_DB=True,
    PORTAL_OTP_PROVIDER=LOCAL_PROVIDER, PORTAL_OTP_HMAC_KEY=OTP_TEST_KEY,
    PORTAL_DEV_OTP_PHONES=["9800000001", "9800000002", "9800000003", "9800000004", "9800000005"],
    PORTAL_OTP_RESEND_SECONDS=0, PORTAL_FACILITY_CODE="A01", ALLOWED_HOSTS=["localhost", "127.0.0.1"])
class ProvenanceTests(TestCase):
    def setUp(self):
        cache.clear()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.enterContext(self.settings(PORTAL_DEV_OTP_OUTBOX=str(Path(self.temp.name).resolve())))
        # Configuration gate tested independently above against named and isolated settings.
        self.enterContext(patch("apps.portal.local_sms.local_otp_configuration_valid", return_value=True))
        self.enterContext(patch("apps.portal.patient_otp.local_otp_configuration_valid", return_value=True))
        facility = Facility.objects.create(code="A01", name="Synthetic", group_code="A01")
        set_module_enabled(facility, "portal", True)
        self.client = APIClient(HTTP_HOST="localhost")

    def post(self, path, data, **kwargs):
        return self.client.post("/api/v1/portal/" + path, data, format="json", **kwargs)

    def register(self, phone, name):
        response = self.post("register/", {"phone": phone, "name": name, "sex": "F",
            "dob": "1990-01-01", "consent": True})
        self.assertEqual(response.status_code, 202)
        code = retrieve_local_code(phone)
        return self.post("otp/verify/", {"challenge_id": response.data["challenge_id"],
            "purpose": "register", "code": code})

    def test_new_accounts_are_synthetic_only_and_can_login(self):
        for i in (1, 2):
            phone = f"980000000{i}"
            result = self.register(phone, f"Synthetic {i}")
            self.assertEqual(result.status_code, 200, result.data)
            account = PatientAccount.objects.get(phone=phone)
            self.assertFalse(account.is_verified)
            self.assertIsNone(account.phone_verified_at)
            self.assertTrue(SyntheticPortalProvenance.objects.filter(account=account).exists())
            self.assertFalse(PatientContact.objects.get(patient=account.patient, kind="mobile").is_verified)
            challenge = self.post("login/", {"phone": phone})
            code = retrieve_local_code(phone)
            data = {"challenge_id": challenge.data["challenge_id"], "purpose": "login", "code": code}
            self.assertEqual(self.post("otp/verify/", data).status_code, 200)
            self.assertEqual(self.post("otp/verify/", data).status_code, 400)

    def test_existing_account_never_authorized_by_phone(self):
        make_verified_account(name="Existing", sex="F", dob="1990-01-01", phone="9800000001")
        response = self.post("login/", {"phone": "9800000001"})
        self.assertEqual(response.status_code, 202)
        from .sms import DeliveryUnavailable
        with self.assertRaises(DeliveryUnavailable):
            retrieve_local_code("9800000001")
        response = self.post("register/", {"phone": "9800000001", "name": "Another",
            "sex": "F", "dob": "1991-01-01", "consent": True})
        self.assertEqual(response.status_code, 202)
        with self.assertRaises(DeliveryUnavailable):
            retrieve_local_code("9800000001")
        self.assertFalse(SyntheticPortalProvenance.objects.exists())

    def test_link_remote_and_production_are_rejected(self):
        response = self.post("link/", {"phone": "9800000001", "uhid": "A01-0000001-7", "consent": True})
        self.assertEqual(response.status_code, 403)
        response = self.post("login/", {"phone": "9800000001"}, REMOTE_ADDR="192.0.2.1")
        self.assertEqual(response.status_code, 503)
        with self.settings(HMS_ENVIRONMENT="production"), patch(
            "apps.portal.local_sms.local_otp_configuration_valid", side_effect=local_otp_configuration_valid
        ):
            from .sms import DeliveryUnavailable, sms_provider
            with self.assertRaises(DeliveryUnavailable):
                sms_provider()

    def test_synthetic_tokens_cannot_be_used_remotely_or_with_trusted_provider(self):
        response = self.register("9800000001", "Synthetic")
        token = response.data["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(self.client.get("/api/v1/portal/me/", REMOTE_ADDR="192.0.2.1").status_code, 401)
        with self.settings(PORTAL_OTP_PROVIDER=""):
            self.assertEqual(self.client.get("/api/v1/portal/me/").status_code, 401)

    def test_local_challenge_cannot_complete_as_trusted_delivery(self):
        response = self.post("register/", {"phone": "9800000001", "name": "Synthetic",
            "sex": "F", "dob": "1990-01-01", "consent": True})
        code = retrieve_local_code("9800000001")
        with self.settings(PORTAL_OTP_PROVIDER=""):
            result = self.post("otp/verify/", {"challenge_id": response.data["challenge_id"],
                "purpose": "register", "code": code})
            self.assertEqual(result.status_code, 400)
        self.assertFalse(PatientAccount.objects.exists())
