"""Profile mapping is scoped, versioned, and separately approved."""
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.utils import timezone

from .models import LabAnalyzerMapping, LabParameter
from .tests import definition
from .tests_analyzers import AnalyzerFixtures, DEVICES, SETTINGS

CATALOGUE = "/api/v1/laboratory/catalogue/"


@override_settings(**SETTINGS)
class AnalyzerMappingTests(AnalyzerFixtures, TestCase):
    def setUp(self):
        super().setUp()
        self.category = self.call(self.manager, CATALOGUE + "categories/",
                                  {"code": "ANZ", "name": "Synthetic Analyzer"}, department="", no_store=False, expected=201)["id"]
        self.unit = self.call(self.manager, CATALOGUE + "units/",
                              {"code": "SUNIT", "symbol": "sunit"}, department="", no_store=False, expected=201)["id"]
        self.published = self.assay("ANZ-1", self.lab)
        self.device = self.register()

    def assay(self, code, department, *, publish=True):
        draft = self.call(self.manager, CATALOGUE + "tests/", {
            "code": code, "kind": "single", "draft": definition(self.category, department.pk, self.unit),
        }, department="", no_store=False, expected=201)
        if not publish:
            return draft["id"]
        result = self.call(self.pathologist, CATALOGUE + f"versions/{draft['id']}/publish/", {
            "expected_revision": draft["revision"], "effective_from": str(timezone.localdate()),
        }, department="", no_store=False)
        return result["id"]

    def entry(self, wire_code="SIM_TEST", version=None, **overrides):
        version = version or self.published
        return {
            "instrument_test_code": wire_code, "instrument_unit": "WIRE_U", "test_version_id": version,
            "parameter_id": str(LabParameter.objects.get(version_id=version).pk), "unit_id": self.unit, **overrides,
        }

    def draft(self, entries, *, latest=0, expected=201):
        body = {"expected_latest": latest, "interface": "synthetic_json", "message_version": 1, "max_payload_bytes": 8192}
        if entries is not None:
            body["mappings"] = entries
        return self.call(self.manager, DEVICES + f"{self.device['id']}/profiles/", body, expected=expected)

    def test_exact_mappings_are_reviewable_and_require_fresh_approval(self):
        original = self.draft([self.entry()])
        self.assertEqual(original["mappings"], [self.entry()])
        approved = self.activate(self.device, original)
        self.assertTrue(approved["approved"])
        revised = self.draft([self.entry("SIM_CHANGED")], latest=1)
        self.assertFalse(revised["approved"])
        self.assertEqual(self.call(self.manager, DEVICES + f"{self.device['id']}/")["active_profile_id"], original["id"])
        self.activate(self.device, revised)
        self.assertTrue(LabAnalyzerMapping.objects.filter(
            profile_id=original["id"], instrument_test_code="SIM_TEST",
        ).exists())

    def test_wrong_scope_unpublished_version_wrong_unit_and_duplicate_codes_are_rejected(self):
        alternate = self.assay("ANZ-OTHER", self.alt)
        unpublished = self.assay("ANZ-DRAFT", self.lab, publish=False)
        for mappings in (
            [self.entry(version=alternate)],
            [self.entry(version=unpublished)],
            [self.entry(unit_id=None)],
            [self.entry(instrument_unit=" ")],
            [self.entry(), self.entry()],
        ):
            self.draft(mappings, expected=400)
        self.assertFalse(LabAnalyzerMapping.objects.exists())

    def test_revised_limits_keep_mappings_unless_explicitly_replaced(self):
        initial = self.draft([self.entry()])
        inherited = self.draft(None, latest=1)
        self.assertEqual(inherited["mappings"], initial["mappings"])
        self.activate(self.device, inherited)
        mapping = LabAnalyzerMapping.objects.get(profile_id=inherited["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabAnalyzerMapping.objects.filter(pk=mapping.pk).update(instrument_unit="OTHER")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabAnalyzerMapping.objects.create(
                profile_id=inherited["id"], parameter=mapping.parameter, unit=mapping.unit,
                instrument_test_code="SIM_EXTRA", instrument_unit="WIRE_U",
            )
        replacement = self.draft([], latest=2)
        self.assertEqual(replacement["mappings"], [])
