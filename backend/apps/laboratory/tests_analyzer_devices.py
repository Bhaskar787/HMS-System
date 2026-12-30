"""Management list filters keep the existing analyzer scope."""
from django.test import TestCase, override_settings

from .tests import client_for
from .tests_analyzers import AnalyzerFixtures, DEVICES, SETTINGS


@override_settings(**SETTINGS)
class AnalyzerDeviceSearchTests(AnalyzerFixtures, TestCase):
    def test_search_and_status_are_scoped_before_pagination(self):
        local, _, _ = self.enabled(code="SIM-ACTIVE")
        self.register("SIM-DISABLED")
        self.register("SIM-ACTIVE-REMOTE", department="ALT")
        found = client_for(self.pathologist).get(
            DEVICES, {"q": "active", "status": "active", "page_size": 1},
            HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB",
        )
        self.assertEqual(found.status_code, 200)
        self.assertEqual(found.data["count"], 1)
        self.assertEqual(found.data["results"][0]["id"], local["id"])
        denied = client_for(self.pathologist).get(
            DEVICES, {"department": "ALT"}, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB",
        )
        self.assertEqual(denied.status_code, 403)
