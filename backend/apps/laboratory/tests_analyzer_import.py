"""Scoped synthetic analyzer review, import, workflow and races."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier
from unittest.mock import patch

from django.core.cache import cache
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase, override_settings
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.core.modules import set_module_enabled

from .models import LabAnalyzerCandidate, LabAnalyzerImport, LabAnalyzerReviewAttempt, LabResultSet, LabSpecimen
from .tests import client_for, definition, staff
from .tests_analyzers import DEVICES, INBOX, SETTINGS
from .tests_critical import CriticalFixtures

REVIEW = "analyzers/inbox/"


class ImportFixtures(CriticalFixtures):
    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)
        def definition_with_optional_note(*args, **kwargs):
            draft = definition(*args, **kwargs)
            draft["parameters"].append({
                "code": "NOTE", "name": "Synthetic note", "position": 2, "value_type": "text", "required": False,
            })
            return draft

        with patch("apps.laboratory.tests_critical.definition", side_effect=definition_with_optional_note):
            self.setup_critical(critical=False)
        set_module_enabled(self.facility, "analyzers", True)
        device = self.device_request(self.manager, DEVICES, {"code": "SYNTH-INTAKE", "name": "Synthetic import"}, 201)
        self.device = device["id"]
        self.draft = self.make_profile()
        self.activate(self.draft)
        self.key = self.device_request(self.manager, DEVICES + f"{self.device}/credentials/rotate/",
                                       {"expected_latest_credential": None}, 201)["authorization"]

    def device_request(self, user, path, body, status):
        response = client_for(user).post(path, body, format="json", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB")
        self.assertEqual(response.status_code, status, response.data)
        return response.data

    def make_profile(self, previous=0, *, entries=None):
        bench = self.item()
        mappings = [{
            "instrument_test_code": "ANZ", "instrument_unit": "", "test_version_id": bench["test_version_id"],
            "parameter_id": bench["parameters"][0]["id"], "unit_id": None,
        }]
        return self.device_request(self.manager, DEVICES + f"{self.device}/profiles/", {
            "expected_latest": previous, "interface": "synthetic_json", "message_version": 1,
            "max_payload_bytes": 8192, "mappings": mappings if entries is None else entries,
        }, 201)

    def activate(self, profile):
        return self.device_request(self.pathologist, DEVICES + f"{self.device}/profiles/{profile['id']}/activate/", {}, 200)

    def receive(self, identifier="A6B-1", specimen=None, *, observations=None):
        body = {"schema_version": 1, "message_id": identifier, "specimen_reference": "SIM-" + (
            self.sample["barcode"] if specimen is None else specimen),
            "observations": observations if observations is not None else [{"test_code": "ANZ", "value": "1.10", "unit": ""}],
        }
        response = APIClient().post(INBOX, json.dumps(body).encode(), content_type="application/json",
                                    HTTP_HOST="localhost", HTTP_AUTHORIZATION=self.key)
        self.assertEqual(response.status_code, 202, response.data)
        return response.data["receipt_id"]

    def validate(self, identifier, previous=0, *, actor=None, expected=201):
        return self.call("post", f"{REVIEW}{identifier}/reviews/", {"expected_review": previous},
                         actor=actor, expected=expected)

    def import_body(self, result, attempt=1):
        return {"expected_review": attempt, "targets": [{
            "ordered_test_id": self.item_id, "result_id": result["id"], "expected_revision": result["revision"],
        }]}

    def promote_message(self, identifier, result, *, actor=None, expected=201):
        return self.call("post", f"{REVIEW}{identifier}/import/", self.import_body(result), actor=actor, expected=expected)


@override_settings(**SETTINGS)
class AnalyzerImportTests(ImportFixtures, TestCase):
    def test_review_and_import_preserve_provenance_and_existing_clinical_workflow(self):
        identifier = self.receive()
        working = self.open_result()
        listing = self.call("get", REVIEW, {"status": "pending", "page_size": 1})
        self.assertEqual(listing["count"], 1)
        self.assertNotIn("encrypted_payload", listing["results"][0])
        self.assertNotIn("external_id", listing["results"][0])
        validated = self.validate(identifier, actor=self.pathologist)
        self.assertEqual(validated["status"], "validated")
        detail = self.call("get", f"{REVIEW}{identifier}/", actor=self.pathologist)
        self.assertEqual(detail["candidates"][0]["value"], "1.10")
        self.assertNotIn("specimen_reference", detail)
        self.promote_message(identifier, working, actor=self.pathologist, expected=403)
        self.promote_message(identifier, working, actor=self.other, expected=403)
        imported = self.promote_message(identifier, working)
        self.assertEqual(imported["results"][0]["revision"], working["revision"] + 1)
        row = self.result(working)
        self.assertEqual(row["state"], "working")
        self.assertTrue(row["observations"][0]["analyzer_imported"])
        provenance = LabAnalyzerCandidate.objects.get()
        self.assertEqual(str(provenance.attempt.message_id), identifier)
        self.assertEqual(str(provenance.mapping.profile_id), self.draft["id"])
        self.assertEqual(provenance.assignment.ordered_test_id.hex, self.item_id.replace("-", ""))
        self.assertEqual(LabResultSet.objects.get(pk=working["id"]).observations.get().analyzer_candidate, provenance)
        self.promote_message(identifier, working, expected=409)
        self.assertEqual(LabAnalyzerImport.objects.count(), 1)
        self.edit(row, self.observations(numeric_value="1.20"), expected=409)
        preserved = self.edit(row, [])
        self.assertTrue(preserved["observations"][0]["analyzer_imported"])
        self.assertEqual(preserved["observations"][0]["numeric_literal"], "1.10")
        verified = self.verified(self.submit_result(preserved))
        token = self.preview(verified)["confirmation"]
        self.review("authorize", verified, actor=self.pathologist, confirmation=token, confirmed=True)
        self.assertEqual(self.result(working)["state"], "authorized")

    def test_bad_barcodes_mappings_units_and_duplicate_targets_quarantine(self):
        good = {"test_code": "ANZ", "value": "1.10", "unit": ""}
        cases = [
            ("000000000000000000000000", [good], "specimen_unavailable"),
            ("PROBE-42", [good], "specimen_unavailable"),
            (None, [{**good, "test_code": "NO_MAP"}], "mapping_missing"),
            (None, [{**good, "unit": "OTHER"}], "unit_mismatch"),
            (None, [{**good, "value": "1.100"}], "invalid_observation"),
            (None, [good, good], "ambiguous_mapping"),
        ]
        for index, (barcode, observations, reason) in enumerate(cases):
            with self.subTest(reason=reason):
                identifier = self.receive(f"case-{index}", barcode, observations=observations)
                row = self.validate(identifier)
                self.assertEqual((row["status"], row["reason"]), ("quarantined", reason))
                self.assertEqual(self.call("get", f"{REVIEW}{identifier}/")["candidates"], [])
        self.assertFalse(LabAnalyzerCandidate.objects.exists())
        self.assertFalse(LabAnalyzerImport.objects.exists())

    def test_conflicting_manual_observations_and_sealed_results_are_never_replaced(self):
        identifier = self.receive()
        self.validate(identifier)
        working = self.edit(self.open_result(), self.observations(numeric_value="1.30"))
        self.promote_message(identifier, working, expected=409)
        self.assertEqual(self.result(working)["observations"][0]["numeric_literal"], "1.30")
        sealed = self.submit_result(working)
        self.promote_message(identifier, sealed, expected=409)
        self.assertFalse(LabAnalyzerImport.objects.exists())

    def test_import_retains_non_conflicting_manual_observation(self):
        note = self.item()["parameters"][1]
        working = self.edit(self.open_result(), [{
            "parameter_id": note["id"], "sample_assignment_ids": [self.item()["accepted_samples"][0]["id"]],
            "text_value": "Synthetic note before import",
        }])
        identifier = self.receive()
        self.validate(identifier)
        self.promote_message(identifier, working)
        active = {observation["parameter_id"]: observation for observation in self.result(working)["observations"]}
        self.assertEqual(active[note["id"]]["text_value"], "Synthetic note before import")
        self.assertFalse(active[note["id"]]["analyzer_imported"])
        self.assertEqual(sum(observation["analyzer_imported"] for observation in active.values()), 1)

    def test_activated_profile_and_specimen_invalidation_block_stale_review(self):
        before = self.receive("before")
        self.validate(before)
        working = self.open_result()
        self.activate(self.make_profile(previous=1))
        self.assertEqual(self.call("get", f"{REVIEW}{before}/")["blocker"], "stale_profile")
        self.promote_message(before, working, expected=409)
        current = self.receive("fresh")
        self.validate(current)
        self.action("invalidate", 3, reason="synthetic_invalidation")
        self.assertEqual(self.call("get", f"{REVIEW}{current}/")["blocker"], "specimen_not_accepted")
        self.promote_message(current, working, expected=409)
        second = self.validate(current, previous=1)
        self.assertEqual(second["reason"], "specimen_not_accepted")
        history = self.call("get", f"{REVIEW}{current}/reviews/")
        self.assertEqual([row["status"] for row in history["results"]], ["quarantined", "validated"])

    def test_pinned_profile_and_scope_do_not_leak_other_patients_or_facilities(self):
        identifier = self.receive()
        self.validate(identifier)
        alt = self.make_technologist("anz-alt", department=self.alt)
        self.call("get", f"{REVIEW}{identifier}/", actor=alt, department="ALT", expected=404)
        self.call("get", REVIEW, actor=self.manager, expected=403)
        superuser = staff(self.facility, "Hospital administrator", "anz-root", superuser=True, clinical=True)
        self.call("get", REVIEW, actor=superuser, expected=403)
        self.patient.is_restricted = True
        self.patient.save(update_fields=["is_restricted"])
        self.call("get", f"{REVIEW}{identifier}/", expected=404)
        self.assertEqual(self.call("get", REVIEW)["count"], 0)

    def test_audit_failure_rolls_back_promotion_and_result_revision(self):
        identifier = self.receive()
        self.validate(identifier)
        working = self.open_result()
        with patch("apps.laboratory.analyzer_review._audit", side_effect=RuntimeError):
            self.promote_message(identifier, working, expected=503)
        self.assertFalse(LabAnalyzerImport.objects.exists())
        self.assertEqual(self.result(working)["revision"], working["revision"])
        self.assertFalse(self.result(working)["observations"])
        self.promote_message(identifier, working)
        self.assertEqual(SecurityAuditEvent.objects.filter(action="analyzers.observations_imported").count(), 1)

    def test_rejected_and_superseded_samples_do_not_supply_assignment(self):
        sample = LabSpecimen.objects.exclude(pk=self.sample["id"]).get()
        old = {"id": str(sample.pk)}
        self.action("receive", 1, specimen=old)
        self.action("reject", 2, reason="synthetic_rejection", specimen=old)
        receipt = self.receive("reject", sample.barcode)
        self.assertEqual(self.validate(receipt)["reason"], "specimen_not_accepted")
        self.action("recollect", 3, specimen=old)
        self.assertEqual(self.validate(receipt, previous=1)["reason"], "specimen_not_accepted")
        self.assertEqual(LabAnalyzerReviewAttempt.objects.filter(message_id=receipt).count(), 2)


@override_settings(**SETTINGS)
class AnalyzerImportConcurrencyTests(ImportFixtures, TransactionTestCase):
    def race(self, *tasks):
        barrier = Barrier(len(tasks), timeout=15)

        def worker(task):
            close_old_connections()
            try:
                barrier.wait()
                return task()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=len(tasks)) as executor:
            jobs = [executor.submit(worker, task) for task in tasks]
            return [job.result(timeout=25) for job in jobs]

    def test_one_import_for_two_competing_staff_requests(self):
        identifier = self.receive()
        self.validate(identifier)
        working = self.open_result()

        def submit():
            return self.bench("post", f"{REVIEW}{identifier}/import/", self.import_body(working)).status_code

        outcomes = self.race(submit, submit)
        self.assertEqual(sorted(outcomes), [201, 409])
        self.assertEqual(LabAnalyzerImport.objects.count(), 1)
        self.assertEqual(LabResultSet.objects.get(pk=working["id"]).observations.count(), 1)

    def test_invalidation_and_import_linearize(self):
        identifier = self.receive()
        self.validate(identifier)
        working = self.open_result()

        def submit():
            return self.bench("post", f"{REVIEW}{identifier}/import/", self.import_body(working)).status_code

        outcomes = self.race(submit, lambda: self.action("invalidate", 3, reason="synthetic_invalidation"))
        self.assertIn(outcomes[0], (201, 409))
        self.assertIsNotNone(LabResultSet.objects.get(pk=working["id"]).invalidated_by_id)
        self.assertEqual(LabAnalyzerImport.objects.count(), int(outcomes[0] == 201))
