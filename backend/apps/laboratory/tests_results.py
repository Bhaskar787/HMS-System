"""Manual result entry and specimen integrity with synthetic observations."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import Group
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.core.models import Department, Facility, FacilityModule, SecurityAuditEvent
from apps.identity.models import PractitionerProfile, RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac

from .models import LabObservation, LabObservationSample, LabResultSet, LabSpecimen
from .tests import client_for, definition, staff
from .tests_disposition import DispositionFixtures
from .tests_orders import CATALOGUE, ORDER_SETTINGS

BENCH = "/api/v1/laboratory/"


class ResultFixtures(DispositionFixtures):
    def setup_results(self):
        self.setup_disposition()
        self.item_id = self.slot["ordered_test_id"]
        self.other = self.make_technologist("bench-other")

    def make_technologist(self, login, *, facility=None, department=None):
        user = staff(facility or self.facility, "Lab technologist", login, scope=department or self.lab)
        PractitionerProfile.objects.create(staff=user.staff_profile, council=PractitionerProfile.Council.NHPC,
                                           registration_no=f"SYNTH-{login}")
        return user

    def bench(self, method, path, data=None, *, actor=None, department="LAB"):
        client = client_for(actor or self.technologist)
        kwargs = {"HTTP_HOST": "localhost", "HTTP_X_DEPARTMENT_CODE": department}
        if method == "get":
            return client.get(BENCH + path, data, **kwargs)
        return getattr(client, method)(BENCH + path, data, format="json", **kwargs)

    def call(self, method, path, data=None, *, expected=200, actor=None, department="LAB"):
        response = self.bench(method, path, data, actor=actor, department=department)
        self.assertEqual(response.status_code, expected, response.data)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        return response.data

    def status(self, state):
        rows = self.call("get", "worklists/", {"workflow_status": state})
        self.assertEqual(rows["count"], 1)
        self.assertEqual(rows["results"][0]["id"], self.item_id)
        return rows["results"][0]

    def item(self):
        return self.call("get", f"items/{self.item_id}/")

    def accept(self, sample=None):
        self.action("receive", 1, specimen=sample)
        self.action("accept", 2, specimen=sample)

    def open_result(self):
        current = self.item()
        if not current["assigned_to_id"]:
            current = self.call("post", f"items/{self.item_id}/claim/", {"expected_revision": current["work_revision"]})
        return self.call("post", f"items/{self.item_id}/results/", {"expected_revision": current["work_revision"]},
                         expected=201)

    def observations(self, rows=None, **overrides):
        detail = self.item()
        return rows if rows is not None else [{
            "parameter_id": detail["parameters"][0]["id"],
            "sample_assignment_ids": [row["id"] for row in detail["accepted_samples"]],
            "numeric_value": "1.20",
            **overrides,
        }]

    def edit(self, result, rows=None, *, expected=200, actor=None):
        return self.call("patch", f"results/{result['id']}/",
                         {"expected_revision": result["revision"], "observations": self.observations(rows)},
                         expected=expected, actor=actor)

    def submit_result(self, result, *, expected=200):
        return self.call("post", f"results/{result['id']}/submit/", {"expected_revision": result["revision"]},
                         expected=expected)


@override_settings(**ORDER_SETTINGS)
class BenchResultTests(ResultFixtures, TestCase):
    def setUp(self):
        self.setup_results()

    def test_worklist_filters_readiness_and_sealed_submission(self):
        self.assertFalse(self.status("awaiting_receipt")["ready_for_testing"])
        self.call("post", f"items/{self.item_id}/claim/", {"expected_revision": 1}, expected=409)
        self.action("receive", 1)
        self.status("awaiting_specimen_acceptance")
        self.action("accept", 2)
        detail = self.item()
        self.assertTrue(self.status("ready_for_testing")["ready_for_testing"])
        today = timezone.localdate()
        filters = {
            "accession": detail["accession"], "performing_department_id": self.lab.pk, "test_id": detail["test_id"],
            "category_id": self.category_id, "priority": detail["priority"], "collection_date": today,
            "receipt_date": today, "ready_for_testing": True, "result_status": "none", "page_size": 1,
        }
        rows = self.call("get", "worklists/", filters)
        self.assertEqual(rows["count"], 1)
        self.assertNotIn(self.patient.uhid, str(rows))
        self.assertNotIn(self.sample["barcode"], str(rows))
        self.assertEqual(self.call("get", "worklists/", {**filters, "receipt_date": today - timedelta(days=1)})["count"], 0)
        self.call("get", "worklists/", {"unsupported": 1}, expected=400)
        original = self.open_result()
        self.status("result_entry_in_progress")
        self.submit_result(original, expected=400)
        entered = self.edit(original)
        self.assertEqual(entered["observations"][0]["numeric_literal"], "1.20")
        self.assertEqual(entered["observations"][0]["reference_status"], "missing")
        self.assertEqual(entered["observations"][0]["samples"][0]["id"], detail["accepted_samples"][0]["id"])
        self.submit_result(original, expected=409)
        edited = self.edit(entered, self.observations(numeric_value="2.50"))
        self.assertEqual(LabObservation.objects.filter(result_set_id=edited["id"]).count(), 2)
        submitted = self.submit_result(edited)
        self.assertEqual(submitted["submitted_by_id"], self.technologist.pk)
        self.edit(edited, expected=409)
        self.status("submitted_for_verification")
        result_audits = SecurityAuditEvent.objects.filter(action__startswith="laboratory.result.")
        self.assertTrue(result_audits.filter(action="laboratory.result.submitted").exists())
        self.assertNotIn("2.50", str(list(result_audits.values_list("metadata", flat=True))))
        for model, kwargs in (
            (LabResultSet, {"revision": 9}), (LabObservation, {"numeric_literal": "6.00"}),
            (LabObservationSample, {"updated_by_id": self.manager.pk}),
        ):
            with self.subTest(model=model), self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.update(**kwargs)

    def test_approved_unavailable_and_invalid_types(self):
        self.accept()
        result = self.open_result()
        sample_ids = self.observations()[0]["sample_assignment_ids"]
        invalid_rows = (
            self.observations(numeric_value=1.20), self.observations(numeric_value="1.234"),
            self.observations(unit_id=str(uuid4())), self.observations(coded_value="MOCK"),
            self.observations(sample_assignment_ids=[str(uuid4())]),
            self.observations(sample_assignment_ids=sample_ids + sample_ids),
            self.observations(unavailable_reason="synthetic_unavailable"),
        )
        for rows in invalid_rows:
            with self.subTest(rows=rows):
                self.edit(result, rows, expected=400)
        self.assertFalse(LabObservation.objects.exists())
        self.assertEqual(LabResultSet.objects.get(pk=result["id"]).revision, 1)
        row = {"parameter_id": self.item()["parameters"][0]["id"], "unavailable_reason": "synthetic_unavailable"}
        entered = self.edit(result, [row])
        submitted = self.submit_result(entered)
        self.assertEqual(submitted["observations"][0]["availability"], "unavailable")
        self.assertEqual(submitted["observations"][0]["reference_status"], "not_applicable")

    def test_role_scope_assignment_and_customized_grants(self):
        self.accept()
        admin = staff(self.facility, "Hospital administrator", "bench-admin", superuser=True, clinical=True)
        self.call("get", "worklists/", actor=admin, expected=403)
        self.call("get", f"items/{self.item_id}/", department="ALT", expected=403)
        self.call("get", f"items/{self.item_id}/", actor=self.pathologist, department="ALT", expected=404)
        remote = Facility.objects.create(code="Z01", name="Synthetic remote", group_code="Z01")
        remote_lab = Department.objects.create(facility=remote, code="LAB", name="Synthetic remote lab")
        remote_tech = self.make_technologist("remote-bench", facility=remote, department=remote_lab)
        self.call("get", f"items/{self.item_id}/", actor=remote_tech, expected=404)
        path = f"items/{self.item_id}/reassign/"
        body = {"assignee_id": self.other.staff_profile.practitioner.pk, "expected_revision": 1}
        self.call("post", path, body, expected=403)
        assigned = self.call("post", path, body, actor=self.pathologist)
        self.assertEqual(assigned["assigned_to_id"], body["assignee_id"])
        self.call("post", f"items/{self.item_id}/results/", {"expected_revision": 2}, expected=403)
        group = Group.objects.get(name="Lab technologist")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.manager)
        RolePermission.objects.get(group=group, permission__code="laboratory.result_enter").delete()
        sync_rbac()
        self.call("post", f"items/{self.item_id}/results/", {"expected_revision": 2}, actor=self.other, expected=403)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.result.authorization_denied").exists())

    def test_handover_preserves_observation_actors_and_denies_previous_owner(self):
        self.accept()
        original = self.edit(self.open_result())
        payload = {"assignee_id": self.other.staff_profile.practitioner.pk, "expected_revision": 2}
        rows = self.observations(numeric_value="2.30")
        assigned = self.call("post", f"items/{self.item_id}/reassign/", payload, actor=self.pathologist)
        self.assertEqual(assigned["work_revision"], 3)
        self.edit(original, rows, expected=403)
        edited = self.edit(original, rows, actor=self.other)
        submitted = self.call("post", f"results/{original['id']}/submit/", {"expected_revision": edited["revision"]},
                              actor=self.other)
        self.assertEqual(submitted["entered_by_id"], self.technologist.pk)
        self.assertEqual(submitted["submitted_by_id"], self.other.pk)
        actors = list(LabObservation.objects.order_by("generation").values_list("created_by_id", flat=True))
        self.assertEqual(actors, [self.technologist.pk, self.other.pk])
        self.call("post", f"items/{self.item_id}/reassign/",
                  {"expected_revision": 3, "assignee_id": self.technologist.staff_profile.practitioner.pk},
                  actor=self.pathologist, expected=409)

    def test_isolation_professional_eligibility_and_module_gate(self):
        awaiting = self.submit()
        response = self.call("get", "worklists/", {"workflow_status": "awaiting_collection"})
        self.assertEqual(response["results"][0]["accession"], awaiting["accession"])
        with override_settings(LABORATORY_SYNTHETIC_ORDERING_ENABLED=False):
            self.call("get", "worklists/", expected=403)
        practitioner = self.technologist.staff_profile.practitioner
        practitioner.valid_until = timezone.localdate() - timedelta(days=1)
        practitioner.save(update_fields=["valid_until"])
        self.call("get", "worklists/", expected=403)
        FacilityModule.objects.filter(facility=self.facility, module_id="laboratory").update(is_enabled=False)
        self.call("get", "worklists/", actor=self.pathologist, expected=403)

    def test_rejected_then_invalidated_result_requires_accepted_replacement(self):
        self.action("receive", 1)
        self.action("reject", 2, reason="synthetic_rejection")
        self.status("recollection_required")
        self.call("post", f"items/{self.item_id}/claim/", {"expected_revision": 1}, expected=409)
        requested = self.action("recollect", 3)
        replacement = self.collect(payload=self.collection_payload(
            self.task_slots(self.order), revision=requested["specimen"]["order_revision"]))["specimen"]
        self.status("awaiting_receipt")
        self.accept(replacement)
        initial = self.open_result()
        entered = self.edit(initial)
        submitted = self.submit_result(entered)
        invalid = self.action("invalidate", 3, specimen=replacement, reason="synthetic_invalidation")
        historical = self.call("get", f"items/{self.item_id}/results/")["results"][0]
        self.assertEqual(historical["invalidated_by_id"], invalid["event"]["id"])
        self.assertEqual(historical["state"], "submitted")
        self.assertEqual(historical["observations"], submitted["observations"])
        self.assertEqual(self.status("recollection_required")["result_status"], "invalidated")
        self.call("post", f"items/{self.item_id}/results/", {"expected_revision": 2}, expected=409)
        requested = self.action("recollect", 4, specimen=replacement)
        next_sample = self.collect(payload=self.collection_payload(
            self.task_slots(self.order), revision=requested["specimen"]["order_revision"]))["specimen"]
        self.assertEqual(next_sample["assignments"][0]["replaces_id"], replacement["assignments"][0]["id"])
        self.accept(next_sample)
        fresh = self.open_result()
        self.assertEqual(fresh["number"], 2)
        self.assertEqual(fresh["observations"], [])
        self.edit(fresh, [{**self.observations()[0],
                           "sample_assignment_ids": [replacement["assignments"][0]["id"]]}], expected=400)

    def test_audit_failure_rolls_back_edit_and_specimen_invalidation(self):
        self.accept()
        result = self.open_result()
        audit = "apps.laboratory.result_services.record_security_event"
        with patch(audit, side_effect=RuntimeError("Synthetic audit failure")), self.assertRaises(RuntimeError):
            self.edit(result)
        self.assertEqual(LabResultSet.objects.get(pk=result["id"]).revision, 1)
        self.assertFalse(LabObservation.objects.exists())
        entered = self.edit(result)
        with patch(audit, side_effect=RuntimeError("Synthetic audit failure")), self.assertRaises(RuntimeError):
            self.action("invalidate", 3, reason="synthetic_invalidation")
        self.assertEqual(LabSpecimen.objects.get(pk=self.sample["id"]).status, "accepted")
        self.assertIsNone(LabResultSet.objects.get(pk=result["id"]).invalidated_by_id)
        self.submit_result(entered)

    def test_typed_values_and_pinned_reference_context(self):
        unit = self.manage.post(CATALOGUE + "units/", {"code": "SYNTH_U", "symbol": "su"},
                                format="json", HTTP_HOST="localhost").data["id"]
        draft = definition(self.category_id, self.lab.pk, unit)
        draft["specimen_requirements"].append({"code": "SECOND", "specimen_type": "SIM_OTHER",
                                               "container_type": "SIM_VIAL"})
        draft["parameters"] += [
            {"code": "SIM_C", "position": 2, "name": "Synthetic code", "value_type": "coded",
             "allowed_values": ["SYNTH_A"]},
            {"code": "SIM_T", "position": 3, "name": "Synthetic text", "value_type": "text"},
        ]
        draft["reference_rules"] = [
            {"parameter_code": "MOCK", "specimen_code": code, "unit_id": unit, "kind": "reference",
             "method": "SYNTH", "effective_from": timezone.localdate(), "lower": "0.01", "upper": "1.23",
             "provenance": "Fictitious fixture"}
            for code in ("MOCK", "SECOND")
        ]
        draft_row = self.manage.post(CATALOGUE + "tests/", {"code": "TYPED", "kind": "single", "draft": draft},
                                     format="json", HTTP_HOST="localhost")
        self.assertEqual(draft_row.status_code, 201, draft_row.data)
        version = self.approve.post(
            CATALOGUE + f"versions/{draft_row.data['id']}/publish/",
            {"expected_revision": 1, "effective_from": timezone.localdate()}, format="json", HTTP_HOST="localhost",
        )
        self.assertEqual(version.status_code, 200, version.data)
        order = self.submit(self.payload(versions=[version.data]))
        slots = self.task_slots(order)
        self.item_id = slots[0]["ordered_test_id"]
        one = self.collect(order=order, payload=self.collection_payload(slots[:1]))["specimen"]
        self.accept(one)
        self.assertFalse(self.item()["ready_for_testing"])
        self.call("post", f"items/{self.item_id}/claim/", {"expected_revision": 1}, expected=409)
        two = self.collect(order=order, payload=self.collection_payload(slots[1:], revision=4))["specimen"]
        self.accept(two)
        result = self.open_result()
        params = self.item()["parameters"]
        sample_ids = [one["assignments"][0]["id"], two["assignments"][0]["id"]]
        decimal = {"parameter_id": params[0]["id"], "sample_assignment_ids": sample_ids[:1],
                   "numeric_value": "1.20", "unit_id": unit}
        code = {"parameter_id": params[1]["id"], "sample_assignment_ids": sample_ids[:1], "coded_value": "SYNTH_A"}
        text = {"parameter_id": params[2]["id"], "sample_assignment_ids": sample_ids[:1], "text_value": " synthetic note "}
        self.edit(result, [decimal, {**code, "coded_value": "UNKNOWN"}, text], expected=400)
        self.edit(result, [decimal, code, {**text, "text_value": 5}], expected=400)
        matched = self.edit(result, [decimal, code, text])
        self.assertEqual(matched["observations"][0]["reference_status"], "matched")
        self.assertIsNotNone(matched["observations"][0]["reference_rule_id"])
        self.assertEqual(matched["observations"][0]["unit_id"], unit)
        self.assertEqual(matched["observations"][2]["text_value"], " synthetic note ")
        ambiguous = self.edit(matched, [{**decimal, "sample_assignment_ids": sample_ids}, code, text])
        self.assertEqual(ambiguous["observations"][0]["reference_status"], "ambiguous")
        self.assertIsNone(ambiguous["observations"][0]["reference_rule_id"])
        self.submit_result(ambiguous)


@override_settings(**ORDER_SETTINGS)
class BenchConcurrencyTests(ResultFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_results()
        self.accept()

    def race(self, jobs):
        gate = Barrier(2, timeout=10)

        def execute(job):
            close_old_connections()
            try:
                gate.wait()
                return job()
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(execute, job) for job in jobs]
            return [future.result(timeout=20).status_code for future in futures]

    def test_competing_claim_and_assignment(self):
        revision = {"expected_revision": 1}
        statuses = self.race([
            lambda: self.bench("post", f"items/{self.item_id}/claim/", revision),
            lambda: self.bench("post", f"items/{self.item_id}/reassign/",
                               {**revision, "assignee_id": self.other.staff_profile.practitioner.pk},
                               actor=self.pathologist),
        ])
        self.assertCountEqual(statuses, [200, 409])
        self.assertEqual(self.item()["work_revision"], 2)

    def test_competing_edits_preserve_single_generation(self):
        result = self.open_result()
        path = f"results/{result['id']}/"
        inputs = [{"expected_revision": 1, "observations": self.observations(numeric_value=value)}
                  for value in ("1.10", "2.20")]
        statuses = self.race([lambda: self.bench("patch", path, inputs[0]),
                              lambda: self.bench("patch", path, inputs[1])])
        self.assertCountEqual(statuses, [200, 409])
        self.assertEqual(LabObservation.objects.get().generation, 2)

    def test_invalidation_and_submission_cannot_leave_live_result(self):
        entered = self.edit(self.open_result())

        def invalidate():
            return client_for(self.pathologist).post(
                BENCH + f"specimens/{self.sample['id']}/invalidate/",
                {"expected_revision": 3, "reason": "synthetic_invalidation"}, format="json",
                HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB", HTTP_IDEMPOTENCY_KEY="bench-race",
            )

        statuses = self.race([
            invalidate,
            lambda: self.bench("post", f"results/{entered['id']}/submit/", {"expected_revision": entered["revision"]}),
        ])
        self.assertEqual(statuses[0], 200)
        self.assertIn(statuses[1], (200, 409))
        saved = LabResultSet.objects.get(pk=entered["id"])
        self.assertIsNotNone(saved.invalidated_by_id)
        self.assertEqual(saved.state, "submitted" if statuses[1] == 200 else "working")
        self.assertEqual(saved.observations.get().numeric_literal, "1.20")
