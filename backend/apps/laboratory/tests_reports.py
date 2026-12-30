"""Synthetic complete reports, secure artifacts and shared order lock races."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from io import StringIO
from pathlib import Path
import tempfile
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.core.models import Department, Facility, NumberSeries, SecurityAuditEvent
from apps.identity.models import RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient

from . import report_pdf, report_storage
from .models import LabOrder, LabOrderedTest, LabReport, LabReportArtifact, LabReportResult, LabReportVersion
from .tests import client_for, definition, staff
from .tests_critical import CriticalFixtures
from .tests_orders import CATALOGUE, ORDER_SETTINGS, synthetic_patient
from .tests_results import BENCH


class ReportFixtures(CriticalFixtures):
    def setup_report(self):
        self.setup_critical()
        self.storage = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(override_settings(LABORATORY_REPORT_STORAGE_ROOT=str(self.storage)))

    def send_report(self, action, *, row=None, key=None, actor=None, department="LAB", **extra):
        client = client_for(actor or self.pathologist)
        context = {"HTTP_HOST": "localhost", "HTTP_X_DEPARTMENT_CODE": department,
                   "HTTP_IDEMPOTENCY_KEY": key or str(uuid4())}
        if action == "prepare":
            order_id = (row or self.order)["id"]
            data = {"expected_order_revision": LabOrder.objects.get(pk=order_id).revision, **extra}
            return client.post(f"{BENCH}orders/{order_id}/reports/", data, format="json", **context)
        if action == "generate":
            data = {"expected_version": row["number"], "expected_attempt": 0, **extra}
            return client.post(f"{BENCH}report-versions/{row['id']}/generate/", data, format="json", **context)
        if action == "pdf":
            return client.get(f"{BENCH}report-versions/{row['id']}/pdf/", **context)
        return client.get(BENCH + action, extra, **context)

    def report_call(self, action, *, expected=200, **kwargs):
        response = self.send_report(action, **kwargs)
        self.assertEqual(response.status_code, expected, getattr(response, "data", ""))
        self.assertEqual(response["Cache-Control"], "private, no-store")
        return response if action == "pdf" else response.data

    def prepare(self, **kwargs):
        return self.report_call("prepare", expected=201, **kwargs)

    def detail(self, row, **kwargs):
        return self.report_call(f"report-versions/{row['id']}/", **kwargs)

    def another_order(self):
        version = LabOrderedTest.objects.get(pk=self.item_id).test_version_id
        self.order = self.submit(self.payload(versions=[{"id": version}]))
        slots = self.task_slots(self.order)
        self.item_id = slots[0]["ordered_test_id"]
        self.sample = self.collect(payload=self.collection_payload(slots))["specimen"]
        self.accept()

    def accept_replacement(self):
        requested = self.action("recollect", 4)
        self.sample = self.collect(payload=self.collection_payload(
            self.task_slots(self.order), revision=requested["specimen"]["order_revision"]))["specimen"]
        self.accept()


@override_settings(**ORDER_SETTINGS)
class ReportTests(ReportFixtures, TestCase):
    def setUp(self):
        self.setup_report()

    def test_complete_report_snapshot_pdf_and_audit(self):
        authorized = self.authorized()
        readiness_path = f"orders/{self.order['id']}/reports/"
        self.assertTrue(self.report_call(readiness_path)["can_prepare"])
        version = self.prepare(key="prepare")
        self.assertEqual(self.report_call(readiness_path)["blockers"], ["already_prepared"])
        self.assertEqual(self.report_call("prepare", key="prepare")["id"], version["id"])
        self.report_call("prepare", expected=409)
        detail = self.detail(version)
        report = LabReport.objects.get()
        self.assertTrue(report.number.startswith(f"LR-{self.facility.pk}-"))
        self.assertEqual(NumberSeries.objects.get(series_type="LIS_REPORT").current_value, 1)
        self.assertEqual(detail["results"][0]["result_set_id"], authorized["id"])
        entry = LabReportResult.objects.get()
        self.assertEqual((entry.verification.action, entry.authorization.action), ("verify", "authorize"))
        self.assertEqual(detail["results"][0]["observations"][0]["value"], "1.20")
        self.assertEqual(detail["unresolved_critical"][0]["status"], "communication_pending")
        self.assertNotIn("mobile", detail["snapshot"])
        self.assertEqual(self.report_call("reports/", ready=True, artifact_status="pending", accession=self.order["accession"])["count"], 1)
        self.patient.name = "Renamed synthetic patient"
        self.patient.save(update_fields=["name"])
        self.assertEqual(self.detail(version)["snapshot"]["patient"], detail["snapshot"]["patient"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabReportVersion.objects.update(snapshot={"replaced": True})
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabReportResult.objects.update(snapshot={})
        artifact = self.report_call("generate", row=version, key="render")
        self.assertEqual(artifact["status"], "ready")
        self.assertEqual(self.report_call("generate", row=version, key="render")["id"], artifact["id"])
        self.report_call("generate", row=version, expected=409)
        reply = self.report_call("pdf", row=version)
        self.assertEqual(reply["Content-Type"], "application/pdf")
        self.assertEqual(reply["X-Content-Type-Options"], "nosniff")
        self.assertIn(report.number, reply["Content-Disposition"])
        self.assertTrue(reply.content.startswith(b"%PDF-"))
        saved = LabReportArtifact.objects.get()
        self.assertEqual(sha256(reply.content).hexdigest(), saved.content_hash)
        self.assertEqual((self.storage / f"{saved.pk.hex}.pdf").stat().st_mode & 0o777, 0o600)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.report.pdf_downloaded").exists())
        self.assertFalse(any("1.20" in str(m) for m in SecurityAuditEvent.objects.filter(
            action__startswith="laboratory.report.").values_list("metadata", flat=True)))

    def test_incomplete_and_unresolved_orders_block_preparation(self):
        self.report_call("prepare", expected=409)
        working = self.reviewed()
        self.report_call("prepare", expected=409)
        self.assertFalse(LabReport.objects.exists())
        # The fixture's other test has no pinned reference interval.
        original = LabOrder.objects.exclude(pk=self.order["id"]).get()
        self.order = {"id": str(original.pk)}
        self.item_id = str(original.items.get().pk)
        self.sample = {"id": str(original.specimens.get().pk)}
        self.accept()
        unresolved = self.verified(self.submit_result(self.edit(self.open_result())))
        self.assertEqual(unresolved["blocking_reasons"], ["missing_reference"])
        self.preview(unresolved, expected=409)
        self.report_call("prepare", expected=409)
        self.assertEqual(working["state"], "verified")

    def test_scope_superuser_denial_and_customization(self):
        self.authorized()
        version = self.prepare()
        self.report_call("prepare", actor=self.technologist, expected=403)
        self.report_call("generate", row=version, actor=self.technologist, expected=403)
        self.detail(version, department="ALT", expected=404)
        remote = Facility.objects.create(code="Z01", group_code="Z01", name="Other synthetic facility")
        Department.objects.create(facility=remote, code="LAB", name="Remote laboratory")
        outsider = staff(remote, "Pathologist", "outside-reports", clinical=True)
        self.detail(version, actor=outsider, expected=404)
        self.report_call("pdf", row=version, actor=outsider, expected=404)
        superuser = staff(self.facility, "Hospital administrator", "admin-reports", clinical=True, superuser=True)
        self.report_call("reports/", actor=superuser, expected=403)
        group = Group.objects.get(name="Pathologist")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.manager)
        RolePermission.objects.get(group=group, permission__code="laboratory.report_internal_read").delete()
        sync_rbac()
        self.detail(version, expected=403)
        self.assertEqual(self.report_call("generate", row=version)["status"], "ready")
        self.report_call("pdf", row=version, expected=403)

    def test_invalidation_preserves_pdf_and_new_version_supersedes(self):
        self.authorized()
        first = self.prepare()
        old = self.report_call("generate", row=first)
        self.action("invalidate", 3, reason="synthetic_invalidation")
        self.report_call("pdf", row=first, expected=409)
        historical = self.detail(first)
        self.assertIsNone(historical["snapshot"])
        self.assertIn("version_invalidated", historical["blocking_reasons"])
        self.assertEqual(LabReportArtifact.objects.get(pk=old["id"]).status, "ready")
        self.assertEqual(len(list(self.storage.glob("*.pdf"))), 1)
        self.accept_replacement()
        self.authorized()
        second = self.prepare()
        self.assertEqual(second["report_id"], first["report_id"])
        self.assertEqual(second["number"], 2)
        self.report_call("generate", row=second)
        self.report_call("pdf", row=first, expected=409)
        self.report_call("pdf", row=second)
        self.assertEqual(len(list(self.storage.glob("*.pdf"))), 2)

    def test_patient_restriction_denies_access_and_merge_is_protected(self):
        self.authorized()
        version = self.prepare()
        self.report_call("generate", row=version)
        self.patient.is_restricted = True
        self.patient.save(update_fields=["is_restricted"])
        self.report_call("pdf", row=version, expected=404)
        self.assertEqual(self.report_call("reports/")["count"], 0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.patient.status = Patient.Status.MERGED
            self.patient.merged_into = synthetic_patient(self.facility, 2, proof=False)
            self.patient.save(update_fields=["status", "merged_into"])

    def test_failure_retry_hash_and_path_security(self):
        self.authorized()
        version = self.prepare()
        with patch("apps.laboratory.report_pdf.render", side_effect=ValueError("Synthetic render error")):
            failed = self.report_call("generate", row=version)
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["failure_code"], "render_failed")
        self.report_call("generate", row=version, expected=409)
        with override_settings(LABORATORY_REPORT_STORAGE_ROOT=str(self.storage / ".." / self.storage.name)):
            denied = self.report_call("generate", row=version, expected_attempt=1)
        self.assertEqual(denied["failure_code"], "storage_failed")
        ready = self.report_call("generate", row=version, expected_attempt=2)
        self.assertEqual(ready["status"], "ready")
        artifact = LabReportArtifact.objects.get(pk=ready["id"])
        path = self.storage / f"{artifact.pk.hex}.pdf"
        path.write_bytes(b"%PDF-incorrect")
        self.report_call("pdf", row=version, expected=409)
        path.unlink()
        path.symlink_to(Path(__file__).resolve())
        self.report_call("pdf", row=version, expected=409)
        with self.assertRaises(report_storage.ArtifactStorageError):
            report_storage.read("../private.pdf", artifact.content_hash, artifact.size)

    def test_audit_rollback_and_unreleased_routes(self):
        self.authorized()
        with patch("apps.laboratory.report_services._audit", side_effect=RuntimeError("Synthetic audit unavailable")):
            self.report_call("prepare", expected=503)
        self.assertFalse(LabReport.objects.exists())
        self.assertFalse(NumberSeries.objects.filter(series_type="LIS_REPORT").exists())
        version = self.prepare()
        self.report_call("generate", row=version)
        with patch("apps.laboratory.report_services._audit", side_effect=RuntimeError("Synthetic audit unavailable")):
            self.report_call("pdf", row=version, expected=503)
        self.assertFalse(SecurityAuditEvent.objects.filter(action="laboratory.report.pdf_downloaded").exists())
        self.assertEqual(client_for(self.doctor).get("/api/v1/portal/lab-reports/", HTTP_HOST="localhost").status_code, 401)
        self.assertEqual(client_for(self.pathologist).post(
            f"{BENCH}report-versions/{version['id']}/issue/", {}, format="json",
            HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB",
        ).status_code, 400)

    def test_generation_audit_failure_leaves_only_a_reclaimable_unready_file(self):
        self.authorized()
        version = self.prepare()
        from . import report_services

        real_audit = report_services._audit

        def fail_ready(request, report, action, **metadata):
            if action == "generated":
                raise RuntimeError("Synthetic artifact audit unavailable")
            return real_audit(request, report, action, **metadata)

        with patch("apps.laboratory.report_services._audit", side_effect=fail_ready):
            response = self.report_call("generate", row=version, expected=503)
            self.assertNotIn("Synthetic artifact audit unavailable", str(response))
        pending = LabReportArtifact.objects.get()
        self.assertEqual(pending.status, "pending")
        self.report_call("pdf", row=version, expected=404)
        self.assertEqual(len(list(self.storage.glob("*.pdf"))), 1)
        with patch("django.utils.timezone.now", return_value=pending.lease_until + timedelta(seconds=1)), override_settings(
            ALLOWED_HOSTS=["localhost"], HMS_ENVIRONMENT="test"
        ):
            call_command("cleanup_laboratory_report_artifacts", stdout=StringIO())
        pending.refresh_from_db()
        self.assertEqual(pending.failure_code, "lease_expired")
        self.assertEqual(list(self.storage.glob("*.pdf")), [])
        self.assertEqual(self.report_call("generate", row=version, expected_attempt=1)["status"], "ready")

    def test_multi_test_panel_and_coded_text_observations(self):
        numeric_id = LabOrderedTest.objects.get(pk=self.item_id).test_version_id
        draft = definition(self.category_id, self.lab.pk)
        draft["parameters"] = [
            {"code": "CODED", "name": "Synthetic category", "position": 1, "value_type": "coded",
             "allowed_values": ["DEMO"]},
            {"code": "TEXT", "name": "Long narrative field", "position": 2, "value_type": "text"},
        ]
        draft["reference_rules"] = [{
            "parameter_code": "CODED", "specimen_code": "MOCK", "method": "SYNTH", "kind": "reference",
            "effective_from": timezone.localdate(), "coded_values": ["DEMO"], "provenance": "Synthetic categorical rule",
        }]
        created = self.manage.post(CATALOGUE + "tests/", {"code": "PAIR", "kind": "single", "draft": draft}, format="json", HTTP_HOST="localhost")
        self.assertEqual(created.status_code, 201, created.data)
        coded = self.approve.post(CATALOGUE + f"versions/{created.data['id']}/publish/",
                                  {"expected_revision": 1, "effective_from": timezone.localdate()}, format="json", HTTP_HOST="localhost")
        self.assertEqual(coded.status_code, 200, coded.data)
        panel = self.make_test("PANEL-REPORT", members=[
            {"member_version_id": str(numeric_id), "position": 1, "required": True},
            {"member_version_id": coded.data["id"], "position": 2, "required": True},
        ])
        self.order = self.submit(self.payload(versions=[panel]))
        slots = self.task_slots(self.order)
        revision = 1
        for slot in slots:
            self.item_id = slot["ordered_test_id"]
            self.sample = self.collect(payload=self.collection_payload([slot], revision=revision))["specimen"]
            self.accept()
            revision += 3
            current = self.open_result()
            context = self.item()
            assignments = [sample["id"] for sample in context["accepted_samples"]]
            values = {"decimal": ("numeric_value", "1.20"), "coded": ("coded_value", "DEMO"),
                      "text": ("text_value", "Café — résumé · <img src='unexpected'>")}
            rows = [{"parameter_id": p["id"], "sample_assignment_ids": assignments,
                     values[p["value_type"]][0]: values[p["value_type"]][1]} for p in context["parameters"]]
            current = self.verified(self.submit_result(self.edit(current, rows)))
            self.review("authorize", current, actor=self.pathologist, confirmation=self.preview(current)["confirmation"], confirmed=True)
        version = self.prepare()
        entries = self.detail(version)["results"]
        self.assertEqual(len(entries), 2)
        self.assertTrue(all(e["panel"] == "Synthetic panel" for e in entries))
        self.assertEqual({o["type"] for e in entries for o in e["observations"]}, {"decimal", "coded", "text"})
        self.assertEqual(self.report_call("generate", row=version)["status"], "ready")


@override_settings(**ORDER_SETTINGS)
class ReportConcurrencyTests(ReportFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_report()

    def run_job(self, operation):
        close_old_connections()
        try:
            return operation()
        finally:
            connections.close_all()

    def test_concurrent_facility_numbering_and_duplicate_prepare(self):
        self.authorized()
        first = self.order
        self.another_order()
        self.authorized()
        second = self.order
        gate = Barrier(2, timeout=10)

        def prepare(order):
            gate.wait()
            return self.send_report("prepare", row=order, key=f"order-{order['id']}")

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.run_job, lambda order=order: prepare(order)) for order in (first, second)]
            self.assertEqual([result.result(timeout=20).status_code for result in futures], [201, 201])
        self.assertEqual(set(LabReport.objects.values_list("sequence", flat=True)), {1, 2})
        self.assertEqual(self.send_report("prepare", row=first, key=f"order-{first['id']}").status_code, 200)
        self.assertEqual(LabReportVersion.objects.count(), 2)

    def test_concurrent_render_replay_and_invalidation(self):
        self.authorized()
        version = self.prepare()
        rendering, proceed = Event(), Event()
        original = report_pdf.render

        def slow(*args):
            rendering.set()
            if not proceed.wait(15):
                raise RuntimeError("Synthetic render gate expired")
            return original(*args)

        with patch("apps.laboratory.report_pdf.render", side_effect=slow), ThreadPoolExecutor(max_workers=1) as pool:
            job = pool.submit(self.run_job, lambda: self.send_report("generate", row=version, key="race"))
            try:
                self.assertTrue(rendering.wait(10))
                self.report_call("generate", row=version, key="race", expected=202)
                self.report_call("generate", row=version, expected=409)
                self.action("invalidate", 3, reason="synthetic_invalidation")
            finally:
                proceed.set()
            response = job.result(timeout=20)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["failure_code"], "version_ineligible")
        self.assertEqual(LabReportArtifact.objects.count(), 1)
        self.assertEqual(list(self.storage.glob("*.pdf")), [])
        self.report_call("pdf", row=version, expected=409)
