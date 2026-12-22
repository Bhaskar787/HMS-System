from django.test import SimpleTestCase, override_settings

from .checks import check_production_transport


@override_settings(
    HMS_ENVIRONMENT="production", DEBUG=False, ALLOWED_HOSTS=["hospital.example"],
    SECURE_SSL_REDIRECT=True, SECURE_HSTS_SECONDS=31536000,
    SESSION_COOKIE_SECURE=True, CSRF_COOKIE_SECURE=True,
    CORS_ALLOWED_ORIGINS=["https://hospital.example"], CSRF_TRUSTED_ORIGINS=[],
)
class ProductionTransportChecksTests(SimpleTestCase):
    def test_secure_configuration_passes(self):
        self.assertEqual(check_production_transport(), [])

    @override_settings(DEBUG=True, ALLOWED_HOSTS=["*"], SECURE_SSL_REDIRECT=False,
                       SECURE_HSTS_SECONDS=0, SESSION_COOKIE_SECURE=False,
                       CSRF_COOKIE_SECURE=False, CORS_ALLOWED_ORIGINS=["http://localhost:5173"])
    def test_unsafe_production_configuration_is_rejected(self):
        self.assertEqual({finding.id for finding in check_production_transport()},
                         {"core.E010", "core.E011", "core.E012", "core.E013", "core.E014"})

    @override_settings(HMS_ENVIRONMENT="development", DEBUG=True)
    def test_local_development_is_exempt(self):
        self.assertEqual(check_production_transport(), [])
