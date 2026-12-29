"""Synthetic independent review, correction, scope, and PostgreSQL races."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import Group
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.core.models import Department, Facility, LifecycleConfirmation, SecurityAuditEvent
from apps.identity.models import RoleAssignment, RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient, PatientDepartmentAccessGrant

from .models import LabObservation, LabResultSet, LabReviewDecision, LabSpecimen
from .tests import client_for, definition, staff
from .tests_orders import CATALOGUE, ORDER_SETTINGS, synthetic_patient
from .tests_results import BENCH, ResultFixtures


class ReviewFixtures(ResultFixtures):
    def setup_review(self, *, reference=True, ambiguous=False):
        self.setup_results()
        self.verifier = self.other
        if reference:
            draft = definition(self.category_id, self.lab.pk)
            codes = ["MOCK"]
            if ambiguous:
                codes.append("SECOND")
                draft["specimen_requirements"].append({"code": "SECOND", "specimen_type": "SIM_REVIEW",
                                                       "container_type": "SIM_VIAL"})
            draft["reference_rules"] = [{
                "parameter_code": "MOCK", "specimen_code": code, "unit_id": None, "kind": "reference",
                "method": "SYNTH", "effective_from": timezone.localdate(), "lower": "0.10", "upper": "1.36",
                "provenance": "Synthetic review fixture only",
            } for code in codes]
            created = self.manage.post(CATALOGUE + "tests/", {"code": "SYNTH_REVIEW", "kind": "single", "draft": draft},
                                       format="json", HTTP_HOST="localhost")
            self.assertEqual(created.status_code, 201, created.data)
            published = self.approve.post(
                CATALOGUE + f"versions/{created.data['id']}/publish/",
                {"expected_revision": 1, "effective_from": timezone.localdate()}, format="json", HTTP_HOST="localhost",
            )
            self.assertEqual(published.status_code, 200, published.data)
            self.order = self.submit(self.payload(versions=[published.data]))
            slots = self.task_slots(self.order)
            self.item_id = slots[0]["ordered_test_id"]
            self.sample = self.collect(payload=self.collection_payload(slots[:1]))["specimen"]
            self.accept()
            if ambiguous:
                second = self.collect(payload=self.collection_payload(slots[1:], revision=4))["specimen"]
                self.accept(second)
        else:
            self.accept()

    def body(self, result, **values):
        return {"expected_revision": result["revision"], "expected_review_version": result["review_version"], **values}

    def send_review(self, action, result, *, actor=None, key=None, department="LAB", **values):
        return client_for(actor or self.verifier).post(
            BENCH + f"results/{result['id']}/{action}/", self.body(result, **values), format="json",
            HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE=department, HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def review(self, action, result, *, expected=200, **kwargs):
        response = self.send_review(action, result, **kwargs)
        self.assertEqual(response.status_code, expected, response.data)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        return response.data

    def result(self, row, *, actor=None):
        return self.call("get", f"results/{row['id']}/", actor=actor or self.verifier)

    def prepared(self):
        return self.submit_result(self.edit(self.open_result()))

    def verified(self, row):
        self.review("verify", row)
        return self.result(row, actor=self.pathologist)

    def preview(self, row, *, actor=None, expected=200):
        return self.call("post", f"results/{row['id']}/authorize/preview/", self.body(row),
                         actor=actor or self.pathologist, expected=expected)


@override_settings(**ORDER_SETTINGS)
class ReviewTests(ReviewFixtures, TestCase):
    def setUp(self):
        self.setup_review()

    def test_verify_and_confirm_authorization_then_read_history(self):
        row = self.prepared()
        self.assertEqual(row["observations"][0]["reference_status"], "matched")
        work = self.call("get", "review-worklist/", {
            "status": "submitted", "accession": self.order["accession"], "performing_department_id": self.lab.pk,
            "submitted_from": timezone.localdate(), "submitted_through": timezone.localdate(), "page_size": 1,
        }, actor=self.verifier)
        self.assertEqual(work["count"], 1)
        self.assertTrue(work["results"][0]["review_eligible"])
        self.assertNotIn(self.patient.uhid, str(work))
        self.assertNotIn("1.20", str(work))
        self.review("verify", row, expected=403, actor=self.technologist)
        verify = self.review("verify", row, key="verify-once")
        self.assertEqual(self.review("verify", row, key="verify-once"), verify)
        self.assertEqual(verify["sealed_revision"], row["revision"])
        self.assertEqual(verify["reviewer_id"], self.verifier.pk)
        self.assertEqual(verify["professional_role"], "Lab technologist")
        self.review("verify", row, expected=409)
        current = self.result(row, actor=self.pathologist)
        self.assertEqual(current["state"], "verified")
        self.assertEqual(current["review_version"], 1)
        self.assertIn("authorize", current["available_actions"])
        self.review("authorize", current, actor=self.pathologist, confirmation="incorrect", confirmed=True, expected=409)
        token = self.preview(current)
        self.review("authorize", current, actor=self.pathologist, confirmation=token["confirmation"], confirmed=False,
                    expected=400)
        authorize = self.review("authorize", current, actor=self.pathologist, confirmation=token["confirmation"],
                                confirmed=True, key="authorize-once")
        self.assertEqual(self.review("authorize", current, actor=self.pathologist, confirmation=token["confirmation"],
                                     confirmed=True, key="authorize-once"), authorize)
        self.review("authorize", current, actor=self.pathologist, confirmation=token["confirmation"], confirmed=True,
                    expected=409)
        self.assertEqual(authorize["sequence"], 2)
        self.assertEqual(authorize["department_id"], self.lab.pk)
        self.assertEqual(authorize["professional_role"], "Pathologist")
        self.assertEqual(self.result(row)["state"], "authorized")
        history = self.call("get", f"results/{row['id']}/reviews/", {"page_size": 1}, actor=self.pathologist)
        self.assertEqual(history["count"], 2)
        self.assertEqual(history["results"][0]["action"], "authorize")
        for model, update in ((LabReviewDecision, {"reason": "x"}), (LabObservation, {"numeric_literal": "9.00"}),
                              (LabResultSet, {"state": "working"})):
            with self.subTest(model=model), self.assertRaises(IntegrityError), transaction.atomic():
                model.objects.update(**update)
        self.edit(row, expected=409)
        self.assertFalse(any("1.20" in str(event.metadata) for event in SecurityAuditEvent.objects.filter(
            action__in=["laboratory.result.verified", "laboratory.result.authorized"])))
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.review.decision_rejected").exists())
        self.assertEqual(client_for(self.pathologist).get("/api/v1/portal/reports/", HTTP_HOST="localhost").status_code,
                         404)

    def test_roles_scope_and_patient_access_are_rechecked(self):
        row = self.prepared()
        elevated = staff(self.facility, "Hospital administrator", "review-superuser", clinical=True, superuser=True)
        self.review("verify", row, actor=elevated, expected=403)
        self.review("verify", row, actor=self.verifier, department="ALT", expected=403)
        self.call("get", f"results/{row['id']}/reviews/", actor=self.pathologist, department="ALT", expected=404)
        remote = Facility.objects.create(code="Z01", name="Synthetic remote", group_code="Z01")
        remote_department = Department.objects.create(facility=remote, code="LAB", name="Remote laboratory")
        remote_actor = self.make_technologist("remote-reviewer", facility=remote, department=remote_department)
        self.review("verify", row, actor=remote_actor, expected=404)
        self.review("verify", row, actor=self.pathologist, expected=403)

        role = RoleAssignment.objects.get(user=self.verifier)
        role.revoked_at = timezone.now()
        role.revoked_by = self.manager
        role.save(update_fields=["revoked_at", "revoked_by"])
        self.review("verify", row, expected=403)
        RoleAssignment.objects.create(user=self.verifier, facility=self.facility, department=self.lab, group=role.group,
                                      valid_from=timezone.localdate() - timedelta(days=3),
                                      valid_to=timezone.localdate() - timedelta(days=1))
        self.review("verify", row, expected=403)

        other = self.make_technologist("review-ineligible")
        practitioner = other.staff_profile.practitioner
        practitioner.valid_until = timezone.localdate() - timedelta(days=1)
        practitioner.save(update_fields=["valid_until"])
        self.review("verify", row, actor=other, expected=403)
        practitioner.valid_until = None
        practitioner.save(update_fields=["valid_until"])
        grant = PatientDepartmentAccessGrant.objects.get(patient=self.patient, department=self.lab)
        grant.closed_at = timezone.now()
        grant.closure = PatientDepartmentAccessGrant.Closure.REVOKED
        grant.closed_by = self.manager
        grant.save(update_fields=["closed_at", "closure", "closed_by"])
        self.review("verify", row, actor=other, expected=404)

    def test_restricted_patient_hidden_and_pending_review_blocks_patient_merge(self):
        row = self.prepared()
        self.patient.is_restricted = True
        self.patient.save(update_fields=["is_restricted"])
        self.review("verify", row, expected=404)
        self.assertEqual(self.call("get", "review-worklist/", actor=self.verifier)["count"], 0)
        self.call("get", f"results/{row['id']}/reviews/", actor=self.pathologist, expected=404)
        target = synthetic_patient(self.facility, 2, proof=False)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.patient.status = Patient.Status.MERGED
            self.patient.merged_into = target
            self.patient.save(update_fields=["status", "merged_into"])
        self.assertEqual(Patient.objects.get(pk=self.patient.pk).status, Patient.Status.ACTIVE)

    def test_incomplete_and_working_results_cannot_be_verified_or_authorized(self):
        row = self.open_result()
        self.submit_result(row, expected=400)
        self.review("verify", row, expected=409, expected_revision=2)
        self.preview({**row, "revision": 2}, expected=409)
        self.assertFalse(LabReviewDecision.objects.exists())

    def test_return_from_verified_requires_new_revision_and_fresh_review(self):
        first = self.prepared()
        verified = self.verified(first)
        original_token = self.preview(verified)["confirmation"]
        self.review("return", verified, actor=self.pathologist, reason="unsupported", expected=400)
        returned = self.review("return", verified, actor=self.pathologist, reason="synthetic_value_check")
        self.assertEqual(returned["sequence"], 2)
        self.review("authorize", verified, actor=self.pathologist, confirmation=original_token, confirmed=True,
                    expected=409)
        self.assertEqual(self.result(first)["state"], "returned")
        second = self.open_result()
        self.assertEqual(second["number"], first["number"] + 1)
        self.assertEqual(second["supersedes_id"], first["id"])
        self.assertEqual(second["review_version"], 0)
        self.assertEqual(second["observations"], [])
        self.assertEqual(self.result(first)["observations"], first["observations"])
        self.review("verify", first, expected=409)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.result.correction_created").exists())
        second = self.submit_result(self.edit(second))
        self.preview(second, expected=409)
        self.verified(second)
        self.assertEqual(LabReviewDecision.objects.count(), 3)

    def test_submitted_return_allowed_by_independent_technologist_only(self):
        first = self.prepared()
        self.review("return", first, actor=self.technologist, reason="synthetic_context_check", expected=403)
        self.review("return", first, actor=self.pathologist, reason="synthetic_context_check", expected=403)
        returned = self.review("return", first, reason="synthetic_context_check")
        self.assertEqual(returned["sequence"], 1)
        self.assertEqual(self.result(first)["state"], "returned")

    def test_earlier_edit_contributor_cannot_verify_or_authorize_after_role_change(self):
        initial = self.open_result()
        emptied = self.edit(initial, [])
        self.call("post", f"items/{self.item_id}/reassign/",
                  {"expected_revision": 2, "assignee_id": self.verifier.staff_profile.practitioner.pk},
                  actor=self.pathologist)
        edited = self.edit(emptied, self.observations(), actor=self.verifier)
        row = self.call("post", f"results/{initial['id']}/submit/", {"expected_revision": edited["revision"]},
                        actor=self.verifier)
        self.assertFalse(LabObservation.objects.filter(created_by=self.technologist).exists())
        self.review("verify", row, actor=self.technologist, expected=403)
        third = self.make_technologist("review-third")
        self.review("verify", row, actor=third)
        verified = self.result(row, actor=self.pathologist)
        for actor in (self.technologist, third):
            practitioner = actor.staff_profile.practitioner
            practitioner.council = practitioner.Council.NMC
            practitioner.save(update_fields=["council"])
            RoleAssignment.objects.create(user=actor, facility=self.facility, department=self.lab,
                                          group=Group.objects.get(name="Pathologist"), valid_from=timezone.localdate())
            self.preview(verified, actor=actor, expected=403)

    def test_authorized_result_invalidation_preserves_reviews_and_requires_replacement(self):
        row = self.verified(self.prepared())
        token = self.preview(row)["confirmation"]
        self.review("authorize", row, actor=self.pathologist, confirmation=token, confirmed=True)
        invalidation = self.action("invalidate", 3, reason="synthetic_invalidation")
        prior = self.result(row)
        self.assertEqual(prior["state"], "authorized")
        self.assertEqual(prior["invalidated_by_id"], invalidation["event"]["id"])
        self.assertEqual(prior["blocking_reasons"], ["specimen_invalidated"])
        self.assertEqual(prior["available_actions"], [])
        self.assertEqual(LabReviewDecision.objects.filter(result_set_id=row["id"]).count(), 2)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.result.review_invalidated").exists())
        self.call("post", f"items/{self.item_id}/results/", {"expected_revision": 2}, expected=409)
        recollect = self.action("recollect", 4)
        fresh = self.collect(payload=self.collection_payload(
            self.task_slots(self.order), revision=recollect["specimen"]["order_revision"]))["specimen"]
        self.accept(fresh)
        replacement = self.open_result()
        self.assertEqual(replacement["supersedes_id"], row["id"])
        self.assertEqual(replacement["observations"], [])
        self.assertEqual(replacement["review_version"], 0)
        self.assertEqual(LabReviewDecision.objects.filter(result_set_id=replacement["id"]).count(), 0)
        self.verified(self.submit_result(self.edit(replacement)))

    def test_audit_error_rolls_back_decision_and_confirmation_consumption(self):
        row = self.prepared()
        with patch("apps.laboratory.review_services._audit", side_effect=RuntimeError("Synthetic review audit failure")):
            with self.assertRaises(RuntimeError):
                self.review("verify", row)
        self.assertEqual(self.result(row)["state"], "submitted")
        self.assertFalse(LabReviewDecision.objects.exists())
        verified = self.verified(row)
        token = self.preview(verified)["confirmation"]
        with patch("apps.laboratory.review_services._audit", side_effect=RuntimeError("Synthetic review audit failure")):
            with self.assertRaises(RuntimeError):
                self.review("authorize", verified, actor=self.pathologist, confirmation=token, confirmed=True)
        self.assertIsNone(LifecycleConfirmation.objects.get().consumed_at)
        self.assertEqual(self.result(row)["state"], "verified")
        self.review("authorize", verified, actor=self.pathologist, confirmation=token, confirmed=True)

    def test_customized_review_grants_and_portal_boundaries(self):
        row = self.prepared()
        for role, code in (("Lab technologist", "laboratory.result_verify"),
                           ("Pathologist", "laboratory.result_authorize")):
            group = Group.objects.get(name=role)
            RolePermissionCustomization.objects.create(group=group, customized_by=self.manager)
            RolePermission.objects.get(group=group, permission__code=code).delete()
        sync_rbac()
        self.review("verify", row, expected=403)
        self.preview(row, expected=403)
        self.call("get", "review-worklist/", actor=self.pathologist, expected=403)
        self.assertFalse(RolePermission.objects.filter(permission__code__in=[
            "laboratory.result_verify", "laboratory.result_authorize",
        ]).exists())
        self.assertEqual(self.result(row)["state"], "submitted")


@override_settings(**ORDER_SETTINGS)
class ReviewReferenceTests(ReviewFixtures, TestCase):
    def test_ambiguous_reference_is_visible_and_blocks_authorization(self):
        self.setup_review(ambiguous=True)
        row = self.prepared()
        self.assertEqual(row["observations"][0]["reference_status"], "ambiguous")
        current = self.verified(row)
        self.assertEqual(current["blocking_reasons"], ["ambiguous_reference"])
        self.assertEqual(current["available_actions"], ["return"])
        self.preview(current, expected=409)

    def test_missing_reference_is_visible_and_blocks_authorization(self):
        self.setup_review(reference=False)
        row = self.verified(self.prepared())
        self.assertEqual(row["blocking_reasons"], ["missing_reference"])
        self.preview(row, expected=409)


@override_settings(**ORDER_SETTINGS)
class ReviewConcurrencyTests(ReviewFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_review()

    def race(self, one, two):
        gate = Barrier(2, timeout=10)

        def execute(job):
            close_old_connections()
            try:
                gate.wait()
                return job().status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(execute, call) for call in (one, two)]
            return [future.result(timeout=24) for future in futures]

    def test_concurrent_verification_is_single_decision(self):
        row = self.prepared()
        results = self.race(lambda: self.send_review("verify", row), lambda: self.send_review("verify", row))
        self.assertCountEqual(results, [200, 409])
        self.assertEqual(LabReviewDecision.objects.count(), 1)

    def test_concurrent_authorization_is_single_decision(self):
        row = self.verified(self.prepared())
        token = self.preview(row)["confirmation"]

        def authorize():
            return self.send_review("authorize", row, actor=self.pathologist, confirmation=token, confirmed=True)

        self.assertCountEqual(self.race(authorize, authorize), [200, 409])
        self.assertEqual(LabReviewDecision.objects.filter(action="authorize").count(), 1)

    def test_return_and_verify_cannot_both_win(self):
        row = self.prepared()
        statuses = self.race(lambda: self.send_review("verify", row),
                             lambda: self.send_review("return", row, reason="synthetic_value_check"))
        self.assertCountEqual(statuses, [200, 409])
        self.assertEqual(LabReviewDecision.objects.count(), 1)

    def test_invalidation_racing_authorization_never_leaves_eligible_result(self):
        row = self.verified(self.prepared())
        token = self.preview(row)["confirmation"]

        def invalidate():
            return client_for(self.technologist).post(
                BENCH + f"specimens/{self.sample['id']}/invalidate/",
                {"expected_revision": 3, "reason": "synthetic_invalidation"}, format="json",
                HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB", HTTP_IDEMPOTENCY_KEY="review-invalidation",
            )

        results = self.race(invalidate, lambda: self.send_review(
            "authorize", row, actor=self.pathologist, confirmation=token, confirmed=True))
        self.assertEqual(results[0], 200)
        self.assertIn(results[1], (200, 409))
        saved = self.result(row)
        self.assertEqual(saved["state"], "authorized" if results[1] == 200 else "verified")
        self.assertEqual(saved["blocking_reasons"], ["specimen_invalidated"])
        self.assertEqual(LabSpecimen.objects.get(pk=self.sample["id"]).status, "invalidated")
        self.assertEqual(LabReviewDecision.objects.filter(action="authorize").count(), int(results[1] == 200))
