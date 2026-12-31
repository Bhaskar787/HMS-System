"""Exercise database identity checks without connecting to the development database."""
from contextlib import contextmanager
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, TestCase, override_settings
from rest_framework.exceptions import PermissionDenied

from .order_access import require_synthetic_database
from .tests_orders import ORDER_SETTINGS, OrderFixtures, synthetic_patient
from .tests import staff


@override_settings(HMS_ENVIRONMENT="development", DEBUG=True,
                   ALLOWED_HOSTS=["localhost", "127.0.0.1"],
                   LABORATORY_SYNTHETIC_ORDERING_ENABLED=True,
                   LABORATORY_ORDER_INTEGRATION_MODE="synthetic_disabled",
                   LABORATORY_DEVELOPMENT_HMS_DB_ENABLED=True,
                   PORTAL_DEV_OTP_ISOLATED=False, PORTAL_DEV_OTP_ALLOW_HMS_DB=True)
class DevelopmentGateTests(SimpleTestCase):
    @contextmanager
    def database(self, **changes):
        db = {"ENGINE": "django.db.backends.postgresql", "HOST": "127.0.0.1",
              "PORT": "5433", "NAME": "hms_db", "OPTIONS": {}}
        db.update(changes)
        with patch("apps.laboratory.order_access.connection") as connection, \
                patch.dict("os.environ", {}, clear=True):
            connection.settings_dict = db
            cursor = connection.cursor.return_value.__enter__.return_value
            cursor.fetchone.return_value = (db["NAME"], "127.0.0.1", int(db["PORT"]))
            yield cursor

    def test_explicit_local_development_and_isolated_modes(self):
        with self.database():
            require_synthetic_database()
            with self.assertRaises(PermissionDenied):
                require_synthetic_database(isolated_only=True)
        with override_settings(LABORATORY_DEVELOPMENT_HMS_DB_ENABLED=False,
                               PORTAL_DEV_OTP_ISOLATED=True, PORTAL_DEV_OTP_ALLOW_HMS_DB=False):
            with self.database(NAME="hms_otp_dev_example"):
                require_synthetic_database()

    def test_disabled_production_and_unsafe_configuration(self):
        for settings in ({"LABORATORY_DEVELOPMENT_HMS_DB_ENABLED": False},
                         {"HMS_ENVIRONMENT": "production"}, {"HMS_ENVIRONMENT": "test"},
                         {"DEBUG": False}, {"ALLOWED_HOSTS": ["*"]},
                         {"PORTAL_DEV_OTP_ALLOW_HMS_DB": False},
                         {"LABORATORY_SYNTHETIC_ORDERING_ENABLED": False},
                         {"LABORATORY_ORDER_INTEGRATION_MODE": ""}):
            with self.subTest(settings=settings), override_settings(**settings), self.database():
                with self.assertRaises(PermissionDenied):
                    require_synthetic_database()
        for changes in ({"HOST": "192.0.2.1"}, {"PORT": "5432"}, {"NAME": "other"},
                        {"OPTIONS": {"service": "remote"}}, {"ENGINE": "django.db.backends.sqlite3"}):
            with self.subTest(changes=changes), self.database(**changes):
                with self.assertRaises(PermissionDenied):
                    require_synthetic_database()

    def test_live_identity_and_server_must_match(self):
        for identity in (("other", "127.0.0.1", 5433), ("hms_db", "192.0.2.1", 5433),
                         ("hms_db", "127.0.0.1", 5432), ("hms_db", None, 5433)):
            with self.subTest(identity=identity), self.database() as cursor:
                cursor.fetchone.return_value = identity
                with self.assertRaises(PermissionDenied):
                    require_synthetic_database()

    def test_local_docker_mapping_requires_verified_loopback_peer(self):
        with self.database() as cursor:
            cursor.fetchone.return_value = ("hms_db", "172.18.0.2", 5432)
            with patch("apps.laboratory.order_access._loopback_database_peer", return_value=True) as peer:
                require_synthetic_database()
                peer.assert_called_once_with("5433")
            with patch("apps.laboratory.order_access._loopback_database_peer", return_value=False):
                with self.assertRaises(PermissionDenied):
                    require_synthetic_database()
            cursor.fetchone.return_value = ("hms_db", "8.8.8.8", 5432)
            with patch("apps.laboratory.order_access._loopback_database_peer", return_value=True):
                with self.assertRaises(PermissionDenied):
                    require_synthetic_database()


@override_settings(**{**ORDER_SETTINGS, "HMS_ENVIRONMENT": "development",
                      "PORTAL_DEV_OTP_ISOLATED": False, "PORTAL_DEV_OTP_ALLOW_HMS_DB": True,
                      "LABORATORY_DEVELOPMENT_HMS_DB_ENABLED": True})
class DevelopmentOrderTests(OrderFixtures, TestCase):
    def setUp(self):
        # Only the identity probe is simulated. All application queries run
        # against Django's disposable PostgreSQL test database.
        identity = MagicMock()
        identity.settings_dict = {"ENGINE": "django.db.backends.postgresql", "HOST": "127.0.0.1",
                                  "PORT": "5433", "NAME": "hms_db", "OPTIONS": {}}
        identity.cursor.return_value.__enter__.return_value.fetchone.return_value = ("hms_db", "127.0.0.1", 5433)
        self.enterContext(patch("apps.laboratory.order_access.connection", identity))
        self.setup_lab()

    def test_verified_patient_allowed_unverified_and_other_scope_denied(self):
        self.submit()
        unverified = synthetic_patient(self.facility, 2, proof=False)
        self.submit(self.payload(patient=unverified), expected=403)
        scoped = staff(self.facility, "Doctor", "scoped-dev", scope=self.clinic, clinical=True)
        self.submit(doctor=scoped, department="ALT", expected=403)
        with override_settings(HMS_ENVIRONMENT="production"):
            self.submit(expected=403)
        with override_settings(LABORATORY_DEVELOPMENT_HMS_DB_ENABLED=False):
            self.submit(expected=403)
