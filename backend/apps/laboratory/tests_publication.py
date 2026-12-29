"""Exact-version synthetic report issuance, clearance, withdrawal, and races."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import Group
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings

from apps.core.models import Department, Facility, LifecycleConfirmation, SecurityAuditEvent
from apps.identity.models import RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac

from .models import LabReportArtifact, LabReportPublication, LabReportVersion
from .tests import client_for, staff
from .tests_orders import ORDER_SETTINGS
from .tests_reports import ReportFixtures
from .tests_results import BENCH

REASONS = {"issue": "synthetic_issue", "disclose-to-portal": "synthetic_disclosure_review",
           "withdraw": "synthetic_safety_hold", "withdraw/preview": "synthetic_safety_hold",
           "amendments": "synthetic_correction"}


class PublicationFixtures(ReportFixtures):
    def setup_publication(self, *, critical=True):
        self.setup_critical(critical=critical)
        self.storage = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(override_settings(LABORATORY_REPORT_STORAGE_ROOT=str(self.storage)))

    def ready_report(self, value="1.10"):
        result = self.authorized(value)
        version = self.prepare()
        self.assertEqual(self.report_call("generate", row=version)["status"], "ready")
        return result, version

    def send_lifecycle(self, action, version, sequence=0, *, actor=None, department="LAB", key=None, **fields):
        client = client_for(actor or self.pathologist)
        if action == "amendments":
            url = f"{BENCH}reports/{version['report_id']}/amendments/"
            fields.setdefault("version_id", version["id"])
        else:
            url = f"{BENCH}report-versions/{version['id']}/{action}/"
        return client.post(
            url, {"expected_version": version["number"], "expected_sequence": sequence, "reason": REASONS[action], **fields},
            format="json", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE=department, HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def lifecycle(self, action, version, sequence=0, *, expected=200, **kwargs):
        response = self.send_lifecycle(action, version, sequence, **kwargs)
        self.assertEqual(response.status_code, expected, response.data)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        return response.data

    def state(self, version, **kwargs):
        return self.report_call(f"report-versions/{version['id']}/lifecycle/", **kwargs)

    def history(self, version, **kwargs):
        return self.report_call(f"reports/{version['report_id']}/lifecycle-history/", **kwargs)

    def acknowledge_critical(self, result):
        notification = self.notification(result)
        self.command("communicate", notification, scenario="delivered")
        self.command("acknowledge", self.current(notification))


@override_settings(**ORDER_SETTINGS)
class PublicationTests(PublicationFixtures, TestCase):
    def setUp(self):
        self.setup_publication()

    def test_exact_issue_and_disclosure_are_independent_idempotent_decisions(self):
        self.authorized("1.10")
        version = self.prepare()
        self.lifecycle("issue", version, expected=409)
        self.assertEqual(self.state(version)["blocking_reasons"], ["artifact_not_ready"])
        artifact = self.report_call("generate", row=version)
        self.assertIn("issue", self.state(version)["available_actions"])
        issue = self.lifecycle("issue", version, key="one-issue")
        self.assertEqual(issue["artifact_id"], artifact["id"])
        self.assertEqual(self.lifecycle("issue", version, key="one-issue"), issue)
        self.lifecycle("disclose-to-portal", version, key="one-issue", expected=409)
        self.assertFalse(self.state(version)["disclosure_authorized"])
        self.lifecycle("disclose-to-portal", version, expected=409)
        disclosed = self.lifecycle("disclose-to-portal", version, 1)
        self.assertEqual(disclosed["artifact_id"], artifact["id"])
        self.assertTrue(self.state(version)["disclosure_authorized"])
        self.assertEqual(self.detail(version)["lifecycle"]["sequence"], 2)
        self.assertEqual([row["action"] for row in self.history(version)["results"]], ["disclose", "issue"])
        self.assertEqual(client_for(self.doctor).get("/api/v1/portal/lab-reports/", HTTP_HOST="localhost").status_code, 401)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.report.lifecycle_issue").exists())
        self.assertNotIn("1.10", str(list(SecurityAuditEvent.objects.filter(
            action__startswith="laboratory.report.lifecycle").values_list("metadata", flat=True))))
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabReportPublication.objects.update(sequence=9)

    def test_pending_failed_and_delivered_require_exact_acknowledgment(self):
        result, version = self.ready_report("1.20")
        for stage in ("no_attempt", "failed", "delivered"):
            if stage != "no_attempt":
                self.command("communicate", self.notification(result), scenario=stage)
            self.lifecycle("issue", version, expected=409)
            self.assertEqual(self.state(version)["blocking_reasons"], ["critical_acknowledgment_pending"])
        self.command("acknowledge", self.notification(result))
        self.lifecycle("issue", version)

    def test_artifact_integrity_checked_again_at_issue_and_clearance(self):
        _, version = self.ready_report()
        artifact = LabReportArtifact.objects.get()
        fn = self.storage / f"{artifact.pk.hex}.pdf"
        before = fn.read_bytes()
        fn.write_bytes(before[:-4] + b"0000")
        self.lifecycle("issue", version, expected=409)
        self.assertFalse(LabReportPublication.objects.exists())
        fn.write_bytes(before)
        self.lifecycle("issue", version)
        fn.unlink()
        self.lifecycle("disclose-to-portal", version, 1, expected=409)
        self.assertFalse(LabReportPublication.objects.filter(action="disclose").exists())

    def test_confirmed_withdrawal_revokes_download_and_clearance(self):
        _, version = self.ready_report()
        self.lifecycle("withdraw/preview", version, expected=409)
        self.lifecycle("issue", version)
        stale = self.lifecycle("withdraw/preview", version, 1)["confirmation"]
        self.lifecycle("disclose-to-portal", version, 1)
        self.lifecycle("withdraw", version, 2, confirmed=True, confirmation=stale, expected=409)
        token = self.lifecycle("withdraw/preview", version, 2)["confirmation"]
        self.lifecycle("withdraw", version, 2, confirmed=True, confirmation=token,
                       reason="synthetic_identity_hold", expected=409)
        self.lifecycle("withdraw", version, 2, confirmed=False, confirmation=token, expected=400)
        event = self.lifecycle("withdraw", version, 2, confirmed=True, confirmation=token, key="withdraw")
        self.assertEqual(self.lifecycle("withdraw", version, 2, confirmed=True, confirmation=token, key="withdraw"), event)
        self.report_call("pdf", row=version, expected=409)
        self.lifecycle("disclose-to-portal", version, 3, expected=409)
        self.assertIsNone(self.detail(version)["snapshot"])
        self.assertFalse(self.state(version)["disclosure_authorized"])
        self.assertEqual(self.state(version)["state"], "withdrawn")
        self.assertEqual(LabReportArtifact.objects.get().status, "ready")
        self.assertEqual(len(list(self.storage.glob("*.pdf"))), 1)

    def test_replacement_needs_own_amendment_issue_and_clearance(self):
        _, original = self.ready_report("1.10")
        self.lifecycle("issue", original)
        self.lifecycle("disclose-to-portal", original, 1)
        self.action("invalidate", 3, reason="synthetic_invalidation")
        self.assertFalse(self.state(original)["disclosure_authorized"])
        self.report_call("pdf", row=original, expected=409)
        self.accept_replacement()
        _, replacement = self.ready_report("1.12")
        self.assertIn("amendment_required", self.state(replacement)["blocking_reasons"])
        self.lifecycle("issue", replacement, 3, expected=409)
        changed = self.lifecycle("amendments", replacement, 3)
        self.assertEqual(changed["previous_version_id"], original["id"])
        self.assertEqual(self.state(replacement)["state"], "amendment_registered")
        self.assertFalse(self.state(replacement)["disclosure_authorized"])
        self.lifecycle("disclose-to-portal", replacement, 4, expected=409)
        self.lifecycle("issue", replacement, 4)
        self.assertEqual(self.state(original)["state"], "superseded")
        self.assertFalse(self.state(replacement)["disclosure_authorized"])
        self.lifecycle("disclose-to-portal", replacement, 5)
        self.assertTrue(self.state(replacement)["disclosure_authorized"])
        self.assertEqual(self.history(replacement)["count"], 6)
        self.assertEqual(LabReportVersion.objects.count(), 2)
        self.assertEqual(len(list(self.storage.glob("*.pdf"))), 2)

    def test_recipient_correction_requires_policy_before_issue(self):
        result, original = self.ready_report("1.20")
        self.acknowledge_critical(result)
        self.lifecycle("issue", original)
        self.action("invalidate", 3, reason="synthetic_invalidation")
        self.accept_replacement()
        _, version = self.ready_report("1.10")
        self.lifecycle("amendments", version, 2)
        self.assertEqual(self.state(version)["blocking_reasons"], ["critical_correction_pending"])
        self.lifecycle("issue", version, 3, expected=409)

    def test_scope_customization_and_superuser_do_not_bypass_lifecycle_grants(self):
        _, version = self.ready_report()
        clinician = staff(self.facility, "Hospital administrator", "pub-super", clinical=True, superuser=True)
        self.lifecycle("issue", version, actor=clinician, expected=403)
        self.lifecycle("issue", version, department="ALT", expected=404)
        self.history(version, actor=self.technologist, expected=403)
        remote = Facility.objects.create(code="Z01", group_code="Z01", name="Other synthetic facility")
        Department.objects.create(facility=remote, code="LAB", name="Other lab")
        outsider = staff(remote, "Pathologist", "pub-remote", clinical=True)
        self.lifecycle("issue", version, actor=outsider, expected=404)
        group = Group.objects.get(name="Pathologist")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.manager)
        RolePermission.objects.filter(group=group, permission__code__in=["laboratory.report_issue",
                                                                         "laboratory.report_history"]).delete()
        sync_rbac()
        self.lifecycle("issue", version, expected=403)
        self.history(version, expected=403)
        self.assertNotIn("issue", self.state(version)["available_actions"])
        self.report_call("pdf", row=version)
        self.patient.is_restricted = True
        self.patient.save(update_fields=["is_restricted"])
        self.state(version, expected=404)

    def test_audit_rollback_preserves_state_and_withdrawal_confirmation(self):
        _, version = self.ready_report()
        audit = "apps.laboratory.publication_services._audit"
        with patch(audit, side_effect=RuntimeError("Synthetic audit failure")):
            self.lifecycle("issue", version, expected=503, key="retry")
        self.assertFalse(LabReportPublication.objects.exists())
        self.lifecycle("issue", version, key="retry")
        token = self.lifecycle("withdraw/preview", version, 1)["confirmation"]
        with patch(audit, side_effect=RuntimeError("Synthetic audit failure")):
            self.lifecycle("withdraw", version, 1, confirmation=token, confirmed=True, expected=503)
        self.assertFalse(LifecycleConfirmation.objects.filter(action="laboratory.report.withdraw", consumed_at__isnull=False).exists())
        self.assertEqual(self.state(version)["state"], "issued")
        self.lifecycle("withdraw", version, 1, confirmation=token, confirmed=True)

    def test_issued_invalidated_report_can_still_be_explicitly_withdrawn(self):
        _, version = self.ready_report()
        self.lifecycle("issue", version)
        self.action("invalidate", 3, reason="synthetic_invalidation")
        self.assertEqual(self.state(version)["state"], "invalidated")
        token = self.lifecycle("withdraw/preview", version, 2)["confirmation"]
        self.lifecycle("withdraw", version, 2, confirmation=token, confirmed=True)
        self.report_call("pdf", row=version, expected=409)


@override_settings(**ORDER_SETTINGS)
class PublicationAssessmentTests(PublicationFixtures, TestCase):
    def test_missing_critical_assessment_does_not_pass_release(self):
        self.setup_publication(critical=False)
        _, version = self.ready_report()
        self.assertEqual(self.state(version)["blocking_reasons"], ["critical_assessment_unresolved"])
        self.lifecycle("issue", version, expected=409)


@override_settings(**ORDER_SETTINGS)
class PublicationConcurrencyTests(PublicationFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_publication()

    def race(self, one, two):
        gate = Barrier(2, timeout=10)

        def run(command):
            close_old_connections()
            try:
                gate.wait()
                return command().status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = pool.submit(run, one), pool.submit(run, two)
            return first.result(timeout=20), second.result(timeout=20)

    def test_concurrent_issue_writes_one_decision(self):
        _, version = self.ready_report()
        result = self.race(lambda: self.send_lifecycle("issue", version), lambda: self.send_lifecycle("issue", version))
        self.assertCountEqual(result, [200, 409])
        self.assertEqual(LabReportPublication.objects.filter(action="issue").count(), 1)

    def test_withdrawal_and_disclosure_cannot_both_use_same_sequence(self):
        _, version = self.ready_report()
        self.lifecycle("issue", version)
        token = self.lifecycle("withdraw/preview", version, 1)["confirmation"]
        statuses = self.race(
            lambda: self.send_lifecycle("withdraw", version, 1, confirmation=token, confirmed=True),
            lambda: self.send_lifecycle("disclose-to-portal", version, 1),
        )
        self.assertCountEqual(statuses, [200, 409])
        if statuses[0] == 200:
            self.assertFalse(self.state(version)["disclosure_authorized"])
            self.report_call("pdf", row=version, expected=409)
        else:
            self.assertTrue(self.state(version)["disclosure_authorized"])

    def test_invalidation_racing_issue_never_leaves_downloadable_artifact(self):
        _, version = self.ready_report()

        def invalidate():
            return client_for(self.technologist).post(
                BENCH + f"specimens/{self.sample['id']}/invalidate/",
                {"expected_revision": 3, "reason": "synthetic_invalidation"}, format="json",
                HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB", HTTP_IDEMPOTENCY_KEY="publication-invalidate",
            )

        invalidated, issued = self.race(invalidate, lambda: self.send_lifecycle("issue", version))
        self.assertEqual(invalidated, 200)
        self.assertIn(issued, (200, 409))
        self.report_call("pdf", row=version, expected=409)
        self.assertFalse(self.state(version)["disclosure_authorized"])
        self.assertEqual(LabReportPublication.objects.filter(action="issue").count(), int(issued == 200))
        self.assertEqual(LabReportPublication.objects.filter(action="invalidate").count(), 1)

    def test_amendment_and_issue_cannot_commit_from_same_sequence(self):
        _, original = self.ready_report()
        self.lifecycle("issue", original)
        self.action("invalidate", 3, reason="synthetic_invalidation")
        self.accept_replacement()
        _, replacement = self.ready_report("1.12")
        amended, issue = self.race(
            lambda: self.send_lifecycle("amendments", replacement, 2),
            lambda: self.send_lifecycle("issue", replacement, 2),
        )
        self.assertEqual((amended, issue), (200, 409))
        self.assertEqual(self.state(replacement)["state"], "amendment_registered")
        self.lifecycle("issue", replacement, 3)
