"""Critical communication regressions using synthetic limits, recipients and delivery scenarios."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth.models import Group
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.core.models import Facility, Department, SecurityAuditEvent
from apps.identity.models import RoleAssignment, RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient

from .critical_services import Assessment, Basis, assess_observation
from .models import LabCriticalEvent, LabCriticalNotification, LabObservation, LabResultSet
from .tests import client_for, definition, staff
from .tests_orders import CATALOGUE, ORDER_SETTINGS, synthetic_patient
from .tests_results import BENCH
from .tests_reviews import ReviewFixtures

CRITICAL = "critical-notifications/"


class CriticalFixtures(ReviewFixtures):
    def setup_critical(self, *, critical=True, ambiguous=False):
        self.setup_results()
        self.verifier = self.other
        draft = definition(self.category_id, self.lab.pk)
        requirements = ["MOCK"]
        if ambiguous:
            requirements.append("SECOND")
            draft["specimen_requirements"].append({
                "code": "SECOND", "specimen_type": "SIM_SECOND", "container_type": "SIM_VIAL",
            })
        draft["reference_rules"] = []
        for code in requirements:
            rule = {
                "parameter_code": "MOCK", "specimen_code": code, "unit_id": None,
                "method": "SYNTH", "effective_from": timezone.localdate(), "lower": "0.10", "upper": "2.00",
                "provenance": "Synthetic fixture only",
            }
            draft["reference_rules"].append({**rule, "kind": "reference"})
            if critical:
                draft["reference_rules"].append({
                    **rule, "kind": "critical", "lower": "0.90", "upper": "1.15", "lower_inclusive": False,
                })
        created = self.manage.post(CATALOGUE + "tests/", {"code": "SYNTH_CRIT", "kind": "single", "draft": draft},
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
            extra = self.collect(payload=self.collection_payload(slots[1:], revision=4))["specimen"]
            self.accept(extra)

    def reviewed(self, value="1.20"):
        row = self.open_result()
        return self.verified(self.submit_result(self.edit(row, self.observations(numeric_value=value))))

    def authorized(self, value="1.20"):
        row = self.reviewed(value)
        token = self.preview(row)["confirmation"]
        self.review("authorize", row, actor=self.pathologist, confirmation=token, confirmed=True)
        return self.result(row)

    def notification(self, row, *, actor=None, department="LAB", expected=200):
        n = LabCriticalNotification.objects.get(result_set_id=row["id"])
        return self.call("get", f"{CRITICAL}{n.pk}/", actor=actor, department=department, expected=expected)

    def current(self, notification, *, actor=None, department="LAB", expected=200):
        return self.call("get", f"{CRITICAL}{notification['id']}/", actor=actor, department=department, expected=expected)

    def send(self, action, notification, *, actor=None, department=None, key=None, **extra):
        by = actor or (self.doctor if action == "acknowledge" else self.technologist)
        scope = department or ("CLINIC" if action == "acknowledge" else "LAB")
        data = {"expected_sequence": notification["sequence"], "expected_revision": notification["sealed_revision"], **extra}
        return client_for(by).post(
            BENCH + f"{CRITICAL}{notification['id']}/{action}/", data, format="json",
            HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE=scope, HTTP_IDEMPOTENCY_KEY=key or str(uuid4()),
        )

    def command(self, action, notification, *, expected=200, **kwargs):
        response = self.send(action, notification, **kwargs)
        self.assertEqual(response.status_code, expected, response.data)
        self.assertEqual(response["Cache-Control"], "private, no-store")
        return response.data


@override_settings(**ORDER_SETTINGS)
class CriticalTests(CriticalFixtures, TestCase):
    def setUp(self):
        self.setup_critical()

    def test_pending_failed_delivered_and_acknowledged(self):
        row = self.reviewed()
        initial = self.notification(row)
        self.assertEqual(initial["assessment"], "critical_matched")
        self.assertIsNotNone(initial["rule_id"])
        self.assertEqual(initial["status"], "communication_pending")
        self.assertEqual(initial["available_actions"], [])
        self.command("communicate", initial, scenario="delivered", expected=409)
        token = self.preview(row)["confirmation"]
        self.review("authorize", row, actor=self.pathologist, confirmation=token, confirmed=True)
        self.assertEqual(self.current(initial)["available_actions"], ["communicate"])
        failure = self.command("communicate", initial, scenario="failed", key="failed")
        self.assertEqual(failure["kind"], "failed")
        self.assertEqual(self.command("communicate", initial, scenario="failed", key="failed"), failure)
        self.command("communicate", initial, scenario="delivered", key="failed", expected=409)
        broken = self.current(initial)
        self.assertEqual(broken["status"], "communication_failed")
        self.current(initial, actor=self.doctor, department="CLINIC", expected=404)
        self.command("acknowledge", broken, expected=404)
        result = self.command("communicate", broken, scenario="delivered")
        self.assertEqual(result["channel"], "synthetic_in_app")
        inbox = self.call("get", CRITICAL, {
            "audience": "recipient", "facility_code": self.facility.code, "performing_department_id": self.lab.pk,
            "accession": self.order["accession"], "recipient_id": self.doctor.staff_profile.practitioner.pk,
            "status": "acknowledgment_pending", "outcome": "communicated", "created_from": timezone.localdate(),
            "created_through": timezone.localdate(), "page_size": 1,
        }, actor=self.doctor, department="CLINIC")
        self.assertEqual(inbox["count"], 1)
        pending = inbox["results"][0]
        self.assertNotIn(self.patient.uhid, str(pending))
        self.assertNotIn("1.20", str(pending))
        self.assertEqual(pending["channel"], "synthetic_in_app")
        self.assertEqual(pending["available_actions"], ["acknowledge"])
        receipt = self.command("acknowledge", pending, key="ack-once")
        self.assertEqual(self.command("acknowledge", pending, key="ack-once"), receipt)
        self.command("acknowledge", pending, expected=409)
        done = self.current(initial)
        self.assertEqual(done["status"], "acknowledged")
        self.assertEqual(done["acknowledgment_actor_id"], self.doctor.pk)
        self.assertEqual(done["communication_actor_id"], self.technologist.pk)
        self.assertEqual(self.result(row)["state"], "authorized")
        history = self.call("get", f"{CRITICAL}{initial['id']}/history/")
        self.assertEqual([event["kind"] for event in history["results"]], ["acknowledged", "communicated", "failed"])
        inbox_history = self.call("get", f"{CRITICAL}{initial['id']}/history/", actor=self.doctor, department="CLINIC")
        self.assertEqual(inbox_history["count"], 2)
        events = SecurityAuditEvent.objects.filter(action__startswith="laboratory.critical.")
        self.assertTrue(events.filter(action="laboratory.critical.communication_attempt").exists())
        self.assertNotIn("1.20", str(list(events.values_list("metadata", flat=True))))

    def test_unrelated_clinician_department_facility_and_superuser_denied(self):
        n = self.notification(self.authorized())
        self.command("communicate", n, scenario="delivered", department="ALT", expected=403)
        self.command("communicate", n, scenario="delivered")
        delivered = self.current(n)
        unrelated = staff(self.facility, "Doctor", "unrelated", clinical=True)
        self.command("acknowledge", delivered, actor=unrelated, expected=404)
        self.assertEqual(self.call("get", CRITICAL, actor=unrelated, department="CLINIC")["count"], 0)
        self.command("acknowledge", delivered, department="LAB", expected=404)
        foreign = Facility.objects.create(code="Z01", group_code="Z01", name="Other synthetic facility")
        Department.objects.create(facility=foreign, code="CLINIC", name="Remote clinic")
        remote = staff(foreign, "Doctor", "remote-cr", clinical=True)
        self.command("acknowledge", delivered, actor=remote, expected=404)
        elevated = staff(self.facility, "Hospital administrator", "c-superuser", clinical=True, superuser=True)
        self.command("acknowledge", delivered, actor=elevated, expected=403)
        self.command("communicate", delivered, actor=elevated, scenario="delivered", expected=403)

    def test_expired_or_revoked_recipient_is_unresolved_until_reauthorized(self):
        row = self.reviewed()
        initial = self.notification(row)
        role = RoleAssignment.objects.get(user=self.doctor)
        role.revoked_at = timezone.now()
        role.revoked_by = self.manager
        role.save(update_fields=["revoked_at", "revoked_by"])
        RoleAssignment.objects.create(user=self.doctor, facility=self.facility, department=self.clinic, group=role.group,
                                      valid_from=timezone.localdate() - timedelta(days=2),
                                      valid_to=timezone.localdate() - timedelta(days=1))
        token = self.preview(row)["confirmation"]
        self.review("authorize", row, actor=self.pathologist, confirmation=token, confirmed=True)
        event = self.command("communicate", initial, scenario="delivered")
        self.assertEqual(event["kind"], "recipient_unresolved")
        pending = self.current(initial)
        self.assertEqual(pending["status"], "recipient_unresolved")
        self.command("acknowledge", pending, expected=403)
        RoleAssignment.objects.create(user=self.doctor, facility=self.facility, department=self.clinic, group=role.group,
                                      valid_from=timezone.localdate())
        self.command("communicate", pending, scenario="delivered")
        self.command("acknowledge", self.current(initial))

    def test_missing_recipient_at_creation_and_customized_grants(self):
        group = Group.objects.get(name="Doctor")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.manager)
        RolePermission.objects.get(group=group, permission__code="laboratory.critical_ack").delete()
        sync_rbac()
        n = self.notification(self.authorized())
        self.assertIsNone(n["responsible_clinician_id"])
        self.assertEqual(n["status"], "recipient_unresolved")
        self.assertEqual(self.command("communicate", n, scenario="delivered")["kind"], "recipient_unresolved")
        self.command("acknowledge", n, expected=403)
        bench = Group.objects.get(name="Lab technologist")
        RolePermissionCustomization.objects.create(group=bench, customized_by=self.manager)
        RolePermission.objects.get(group=bench, permission__code="laboratory.critical_notify").delete()
        sync_rbac()
        self.command("communicate", n, scenario="failed", expected=403)

    def test_restriction_and_merge_protection(self):
        row = self.authorized()
        n = self.notification(row)
        self.command("communicate", n, scenario="delivered")
        pending = self.current(n)
        self.patient.is_restricted = True
        self.patient.save(update_fields=["is_restricted"])
        self.command("acknowledge", pending, expected=404)
        self.assertEqual(self.call("get", CRITICAL)["count"], 0)
        self.assertEqual(self.call("get", CRITICAL, actor=self.doctor, department="CLINIC")["count"], 0)
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.patient.status = Patient.Status.MERGED
            self.patient.merged_into = synthetic_patient(self.facility, 2, proof=False)
            self.patient.save(update_fields=["status", "merged_into"])
        self.assertEqual(Patient.objects.get(pk=self.patient.pk).status, Patient.Status.ACTIVE)

    def test_within_limits_and_incorrect_units(self):
        ready = self.open_result()
        self.edit(ready, self.observations(unit_id=str(uuid4())), expected=400)
        reviewed = self.verified(self.submit_result(self.edit(ready, self.observations(numeric_value="1.10"))))
        n = self.notification(reviewed)
        self.assertEqual(n["assessment"], "within_limits")
        self.assertEqual(self.call("get", CRITICAL)["count"], 0)
        self.assertEqual(self.call("get", CRITICAL, {"status": "within_limits"})["count"], 1)
        observation = LabObservation.objects.get(result_set_id=reviewed["id"])
        samples = [link.assignment for link in observation.sample_links.all()]
        observation.unit_id = uuid4()
        self.assertEqual(assess_observation(observation, samples, {}), (Assessment.UNAVAILABLE, Basis.CONTEXT, None))

    def test_exclusive_boundary_and_idempotent_reassessment(self):
        row = self.reviewed("0.90")
        n = self.notification(row)
        self.assertEqual(n["assessment"], "critical_matched")
        endpoint = f"results/{row['id']}/critical-notifications/"
        self.assertEqual(self.call("post", endpoint, self.body(row))["created"], 0)
        self.assertEqual(self.call("post", endpoint, self.body(row))["created"], 0)
        self.assertEqual(LabCriticalNotification.objects.filter(result_set_id=row["id"]).count(), 1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabCriticalNotification.objects.filter(pk=n["id"]).update(sealed_revision=9)

    def test_return_correct_and_supersede(self):
        row = self.reviewed()
        initial = self.notification(row)
        self.review("return", row, actor=self.pathologist, reason="synthetic_context_check")
        self.assertEqual(self.current(initial)["status"], "returned")
        second = self.open_result()
        self.assertEqual(second["supersedes_id"], row["id"])
        self.assertEqual(self.current(initial)["status"], "superseded")
        self.command("communicate", initial, scenario="delivered", expected=409)
        current = self.verified(self.submit_result(self.edit(second)))
        new = self.notification(current)
        self.assertNotEqual(new["id"], initial["id"])
        self.assertEqual(new["predecessor_id"], initial["id"])
        self.assertEqual(new["sequence"], 0)

    def test_invalidation_retains_acknowledgment_and_tracks_corrected_obligation(self):
        row = self.authorized()
        old = self.notification(row)
        self.command("communicate", old, scenario="delivered")
        self.command("acknowledge", self.current(old))
        invalidated = self.action("invalidate", 3, reason="synthetic_invalidation")
        past = self.current(old)
        self.assertEqual(past["status"], "invalidated")
        self.assertIsNotNone(past["acknowledgment_at"])
        self.command("acknowledge", past, expected=409)
        history = self.call("get", f"{CRITICAL}{old['id']}/history/")["results"]
        self.assertEqual(history[0]["specimen_event_id"], invalidated["event"]["id"])
        recollected = self.action("recollect", 4)
        replacement = self.collect(payload=self.collection_payload(
            self.task_slots(self.order), revision=recollected["specimen"]["order_revision"]))["specimen"]
        self.accept(replacement)
        new = self.reviewed("1.10")
        corrected = self.notification(new)
        self.assertEqual(corrected["status"], "correction_review_required")
        self.assertTrue(corrected["correction_review_required"])
        self.assertEqual(corrected["predecessor_id"], old["id"])
        self.assertIsNone(corrected["acknowledgment_at"])
        self.current(corrected, actor=self.doctor, department="CLINIC", expected=404)

    def test_audit_failure_rolls_back_assessment_and_communication(self):
        submitted = self.submit_result(self.edit(self.open_result()))
        with patch("apps.laboratory.critical_services._audit", side_effect=RuntimeError("Synthetic audit unavailable")):
            with self.assertRaises(RuntimeError):
                self.review("verify", submitted)
        self.assertEqual(self.result(submitted)["state"], "submitted")
        self.assertFalse(LabCriticalNotification.objects.exists())
        reviewed = self.verified(submitted)
        token = self.preview(reviewed)["confirmation"]
        self.review("authorize", reviewed, actor=self.pathologist, confirmation=token, confirmed=True)
        n = self.notification(reviewed)
        with patch("apps.laboratory.critical_services._audit", side_effect=RuntimeError("Synthetic audit unavailable")):
            with self.assertRaises(RuntimeError):
                self.command("communicate", n, key="audit-rollback", scenario="delivered")
        self.assertFalse(LabCriticalEvent.objects.exists())
        event = self.command("communicate", n, key="audit-rollback", scenario="delivered")
        self.assertEqual(event["kind"], "communicated")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabCriticalEvent.objects.filter(pk=event["id"]).update(sequence=9)

    def test_clinical_activation_and_release_disabled(self):
        n = self.notification(self.authorized())
        with override_settings(LABORATORY_SYNTHETIC_ORDERING_ENABLED=False):
            self.call("get", CRITICAL, expected=403)
            self.command("communicate", n, scenario="delivered", expected=403)
        self.assertEqual(client_for(self.doctor).get("/api/v1/portal/reports/", HTTP_HOST="localhost").status_code, 404)
        self.assertEqual(client_for(self.pathologist).post(
            BENCH + f"report-versions/{uuid4()}/issue/", {"expected_version": 1, "expected_sequence": 0, "reason": "synthetic_issue"}, format="json", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB",
        ).status_code, 404)
        self.assertFalse(LabCriticalEvent.objects.exists())


@override_settings(**ORDER_SETTINGS)
class CriticalRuleExceptionTests(CriticalFixtures, TestCase):
    def test_missing_critical_rule_visible_with_authorizable_reference(self):
        self.setup_critical(critical=False)
        row = self.authorized()
        n = self.notification(row)
        self.assertEqual(n["assessment"], "assessment_unavailable")
        self.assertEqual(n["basis"], "missing_rule")
        self.assertEqual(n["status"], "assessment_unresolved")
        self.command("communicate", n, scenario="delivered", expected=409)

    def test_ambiguous_critical_rule_never_attempted(self):
        self.setup_critical(ambiguous=True)
        row = self.reviewed()
        n = self.notification(row)
        self.assertEqual(n["assessment"], "ambiguous_rule")
        self.assertIsNone(n["rule_id"])
        self.command("communicate", n, scenario="delivered", expected=409)
        self.assertFalse(LabCriticalEvent.objects.exists())


@override_settings(**ORDER_SETTINGS)
class CriticalConcurrencyTests(CriticalFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_critical()

    def race(self, one, two):
        gate = Barrier(2, timeout=10)

        def execute(command):
            close_old_connections()
            try:
                gate.wait()
                return command().status_code
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(execute, command) for command in (one, two)]
            return [future.result(timeout=25) for future in futures]

    def test_concurrent_acknowledgment_creates_one_event(self):
        n = self.notification(self.authorized())
        self.command("communicate", n, scenario="delivered")
        ready = self.current(n)
        self.assertCountEqual(self.race(lambda: self.send("acknowledge", ready),
                                        lambda: self.send("acknowledge", ready)), [200, 409])
        self.assertEqual(LabCriticalEvent.objects.filter(kind="acknowledged").count(), 1)

    def test_correction_and_communication_cannot_deliver_preliminary_result(self):
        row = self.reviewed()
        n = self.notification(row)
        returned, communicated = self.race(
            lambda: self.send_review("return", row, actor=self.pathologist, reason="synthetic_value_check"),
            lambda: self.send("communicate", n, scenario="delivered"),
        )
        self.assertEqual((returned, communicated), (200, 409))
        self.assertEqual(self.current(n)["status"], "returned")
        self.assertFalse(LabCriticalEvent.objects.filter(kind="communicated").exists())

    def test_communication_racing_invalidation_never_leaves_actionable_alert(self):
        n = self.notification(self.authorized())

        def invalidate():
            return client_for(self.technologist).post(
                BENCH + f"specimens/{self.sample['id']}/invalidate/",
                {"expected_revision": 3, "reason": "synthetic_invalidation"}, format="json",
                HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB", HTTP_IDEMPOTENCY_KEY="critical-invalidation",
            )

        invalidated, communicated = self.race(invalidate, lambda: self.send("communicate", n, scenario="delivered"))
        self.assertEqual(invalidated, 200)
        self.assertIn(communicated, (200, 409))
        self.assertEqual(self.current(n)["status"], "invalidated")
        self.assertEqual(self.current(n)["available_actions"], [])
        self.assertEqual(LabCriticalEvent.objects.filter(kind="communicated").count(), int(communicated == 200))
