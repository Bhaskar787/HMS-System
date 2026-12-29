"""Synthetic collection regressions, including PostgreSQL lock and barcode races."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import patch
from xml.etree import ElementTree

from django.contrib.auth.models import Group
from django.db import IntegrityError, close_old_connections, connection, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.core.models import Department, Facility, FacilityModule, SecurityAuditEvent
from apps.identity.models import PractitionerProfile, RoleAssignment, RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac
from apps.patients.merge_services import inspect_pair
from apps.patients.models import Patient

from . import order_access, order_services
from .models import LabCommandReceipt, LabOrder, LabOrderedTest, LabSpecimen, LabSpecimenAssignment, LabSpecimenEvent
from .tests import client_for, definition, staff
from .tests_orders import CATALOGUE, ORDER_SETTINGS, ORDERS, OrderFixtures, scoped_post, synthetic_patient

COLLECTION = "/api/v1/laboratory/collection/"
SPECIMENS = "/api/v1/laboratory/specimens/"


class SpecimenFixtures(OrderFixtures):
    def setup_specimens(self):
        self.setup_lab()
        self.nurse = staff(self.facility, "Nurse", "synthetic-nurse", scope=self.clinic, clinical=True, home=self.alt)
        PractitionerProfile.objects.filter(staff__user=self.nurse).update(council=PractitionerProfile.Council.NNC)
        self.collection_grant = self.grant_patient(self.clinic)
        self.order = self.submit()
        self.slot = self.tasks()["results"][0]["requirements"][0]

    def tasks(self, user=None, department="CLINIC", expected=200):
        response = client_for(user or self.nurse).get(COLLECTION, HTTP_HOST="localhost",
                                                     HTTP_X_DEPARTMENT_CODE=department)
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def collection_payload(self, slots=None, revision=1, **overrides):
        slots = slots or [self.slot]
        return {
            "expected_revision": revision,
            "confirmed_uhid": self.patient.uhid,
            "confirmed_patient_name": self.patient.name,
            "specimen_type": slots[0]["specimen_type"],
            "container_type": slots[0]["container_type"],
            "assignments": [{"ordered_test_id": slot["ordered_test_id"], "requirement_id": slot["requirement_id"]}
                            for slot in slots],
            **overrides,
        }

    def collect(self, *, order=None, payload=None, key=None, expected=201, user=None, department="CLINIC"):
        response = scoped_post(client_for(user or self.nurse), ORDERS + f"{(order or self.order)['id']}/collect/",
                               payload or self.collection_payload(), department=department, key=key)
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def label(self, specimen, *, revision=1, reprint=False, key=None, expected=200):
        path = SPECIMENS + f"{specimen['id']}/label/" + ("reprint/" if reprint else "")
        payload = {"expected_revision": revision}
        if reprint:
            payload["reason"] = "output_failure"
        response = scoped_post(client_for(self.nurse), path, payload, department="CLINIC", key=key)
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def shared_test(self, code, group, *, container="SIM_VIAL"):
        draft = definition(self.category_id, self.lab.pk)
        draft["specimen_requirements"][0].update(sharing_group=group, container_type=container)
        response = self.manage.post(CATALOGUE + "tests/",
                                    {"code": code, "kind": "single", "draft": draft}, format="json", HTTP_HOST="localhost")
        self.assertEqual(response.status_code, 201, response.data)
        row = response.data
        response = self.approve.post(CATALOGUE + f"versions/{row['id']}/publish/",
                                     {"expected_revision": 1, "effective_from": timezone.localdate()}, format="json",
                                     HTTP_HOST="localhost")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def task_slots(self, order):
        return next(row["requirements"] for row in self.tasks()["results"] if row["id"] == order["id"])


@override_settings(**ORDER_SETTINGS)
class SpecimenTests(SpecimenFixtures, TestCase):
    def setUp(self):
        self.setup_specimens()

    def test_collection_task_progress_provenance_and_audit(self):
        task = self.tasks()["results"][0]
        self.assertEqual(task["patient_uhid"], self.patient.uhid)
        self.retire(self.test)
        row = self.collect()
        specimen, event = row["specimen"], row["event"]
        self.assertEqual(specimen["status"], "collected")
        self.assertEqual(specimen["order_revision"], 2)
        self.assertEqual(event["kind"], "collected")
        self.assertEqual(event["actor"], self.nurse.pk)
        self.assertEqual(specimen["assignments"][0]["requirement_id"], self.slot["requirement_id"])
        self.assertRegex(specimen["barcode"], r"^[0-9A-F]{24}$")
        self.assertNotIn(self.patient.uhid, specimen["barcode"])
        self.assertEqual(LabOrder.objects.get(pk=self.order["id"]).status, LabOrder.Status.IN_PROGRESS)
        self.assertEqual(self.tasks()["count"], 0)
        events = SecurityAuditEvent.objects.filter(resource_id=specimen["id"], action__startswith="laboratory.specimen.")
        self.assertEqual({row.action for row in events}, {
            "laboratory.specimen.collected", "laboratory.specimen.assigned", "laboratory.specimen.barcode_issued",
        })
        for row in events:
            self.assertNotIn(specimen["barcode"], str(row.metadata))
            self.assertNotIn(self.patient.uhid, str(row.metadata))

    def test_multiple_specimens_with_same_type_unshared(self):
        order = self.submit(self.payload(versions=[self.test, self.test]))
        slots = self.task_slots(order)
        self.collect(order=order, payload=self.collection_payload(slots), expected=400)
        first = self.collect(order=order, payload=self.collection_payload(slots[:1]))
        self.assertEqual(len(self.task_slots(order)), 1)
        second = self.collect(order=order, payload=self.collection_payload(slots[1:], revision=2))
        self.assertNotEqual(first["specimen"]["barcode"], second["specimen"]["barcode"])
        self.assertEqual(LabSpecimen.objects.filter(order_id=order["id"]).count(), 2)
        self.assertEqual(second["specimen"]["order_revision"], 3)

    def test_explicit_shared_specimen_and_matching_container(self):
        first = self.shared_test("SYNTH-A-SHARED", " DEMO ")
        second = self.shared_test("SYNTH-B-SHARED", "demo")
        different_container = self.shared_test("SYNTH-C-SHARED", "demo", container="OTHER_VIAL")
        order = self.submit(self.payload(versions=[first, second, different_container]))
        slots = self.task_slots(order)
        self.assertTrue(all(slot["sharing_group"] == "DEMO" for slot in slots))
        self.collect(order=order, payload=self.collection_payload([slots[0], slots[2]]), expected=400)
        result = self.collect(order=order, payload=self.collection_payload(slots[:2]))
        self.assertEqual(len(result["specimen"]["assignments"]), 2)
        self.assertEqual(LabSpecimen.objects.get(pk=result["specimen"]["id"]).ordered_tests.count(), 2)
        self.assertEqual(self.task_slots(order)[0]["requirement_id"], slots[2]["requirement_id"])

    def test_mismatched_pinned_requirement_and_order_are_rejected(self):
        second = self.shared_test("SYNTH-ANOTHER", "")
        order = self.submit(self.payload(versions=[second]))
        other_slot = self.task_slots(order)[0]
        self.collect(payload=self.collection_payload([{**self.slot, "requirement_id": other_slot["requirement_id"]}]),
                     expected=400)
        self.collect(payload=self.collection_payload([other_slot]), expected=400)
        self.collect(payload=self.collection_payload(specimen_type="OTHER"), expected=400)
        self.collect(payload=self.collection_payload(container_type="OTHER"), expected=400)
        self.collect(payload=self.collection_payload([self.slot, self.slot]), expected=400)
        self.assertFalse(LabSpecimen.objects.exists())

    def test_cross_facility_assignment_is_rejected(self):
        remote = Facility.objects.create(code="Z01", name="Synthetic remote", group_code="Z01")
        department = Department.objects.create(facility=remote, code="LAB", name="Synthetic remote lab", is_clinical=True)
        manager = client_for(staff(remote, "Hospital administrator", "remote-spec-manager"))
        reviewer = client_for(staff(remote, "Pathologist", "remote-spec-reviewer", clinical=True))
        doctor = client_for(staff(remote, "Doctor", "remote-spec-doctor", clinical=True))
        patient = synthetic_patient(remote, 3)
        category = manager.post(CATALOGUE + "categories/", {"code": "DEMO", "name": "Synthetic"}, format="json",
                                HTTP_HOST="localhost")
        draft = manager.post(CATALOGUE + "tests/", {"code": "DEMO", "kind": "single",
            "draft": definition(category.data["id"], department.pk)}, format="json", HTTP_HOST="localhost")
        published = reviewer.post(CATALOGUE + f"versions/{draft.data['id']}/publish/",
            {"expected_revision": 1, "effective_from": timezone.localdate()}, format="json", HTTP_HOST="localhost")
        self.assertEqual(published.status_code, 200, published.data)
        order = scoped_post(doctor, ORDERS, self.payload(versions=[published.data], patient=patient), department="LAB")
        self.assertEqual(order.status_code, 201, order.data)
        item = order.data["items"][0]
        requirement = LabOrderedTest.objects.get(pk=item["id"]).test_version.specimen_requirements.get()
        payload = self.collection_payload()
        payload["assignments"] = [{"ordered_test_id": item["id"], "requirement_id": str(requirement.pk)}]
        self.collect(payload=payload, expected=400)
        self.collect(order=order.data, expected=404)
        self.assertFalse(LabSpecimenAssignment.objects.exists())

    def test_permission_professional_scope_and_customization(self):
        self.tasks(user=self.technologist, expected=403)
        self.tasks(user=self.manager, expected=403)
        self.tasks(user=staff(self.facility, None, "synthetic-root", superuser=True), expected=403)
        self.tasks(department="ALT", expected=403)
        self.collect(user=staff(self.facility, "Nurse", "nurse-unregistered"), expected=403)
        PractitionerProfile.objects.filter(staff__user=self.nurse).update(valid_until=timezone.localdate() - timedelta(days=1))
        self.collect(expected=403)
        group = Group.objects.get(name="Nurse")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.manager)
        RolePermission.objects.filter(group=group, permission__code="laboratory.collect").delete()
        sync_rbac()
        self.assertFalse(RolePermission.objects.filter(group=group, permission__code="laboratory.collect").exists())
        self.assertTrue(RolePermission.objects.filter(group=group, permission__code="laboratory.write").exists())
        self.tasks(expected=403)

    def test_restricted_and_merged_patients_are_unavailable(self):
        self.patient.is_restricted = True
        self.patient.save(update_fields=["is_restricted"])
        self.collect(expected=404)
        self.assertEqual(self.tasks()["count"], 0)
        self.patient.is_restricted = False
        self.patient.status = Patient.Status.MERGED
        self.patient.merged_into = synthetic_patient(self.facility, 2, proof=False)
        self.patient.save(update_fields=["is_restricted", "status", "merged_into"])
        self.collect(expected=404)
        self.assertFalse(LabSpecimen.objects.exists())

    def test_active_collection_blocks_merge_but_respects_restriction(self):
        row = self.collect()
        target = synthetic_patient(self.facility, 2, proof=False)
        _, summary = inspect_pair(self.patient, target, self.facility)
        self.assertIn("Collected laboratory specimens require separate resolution.", summary["blockers"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            self.patient.status = Patient.Status.MERGED
            self.patient.merged_into = target
            self.patient.save(update_fields=["status", "merged_into"])
        self.patient.refresh_from_db()
        self.patient.is_restricted = True
        self.patient.save(update_fields=["is_restricted"])
        self.label(row["specimen"], expected=404)
        self.assertTrue(LabSpecimen.objects.filter(pk=row["specimen"]["id"]).exists())

    def test_duplicate_collection_and_retry_scope(self):
        first = self.collect(key="stable-collection")
        replay = self.collect(key="stable-collection", expected=200)
        self.assertEqual(first, replay)
        self.collect(payload=self.collection_payload(revision=2), key="stable-collection", expected=409)
        self.collect(payload=self.collection_payload(revision=2), expected=409)
        self.assertEqual(LabSpecimen.objects.count(), 1)
        self.assertEqual(LabSpecimenEvent.objects.count(), 1)
        self.assertEqual(LabOrder.objects.get(pk=self.order["id"]).revision, 2)
        FacilityModule.objects.filter(facility=self.facility, module_id="laboratory").update(is_enabled=False)
        self.collect(key="stable-collection", expected=403)

    def test_identity_conflict_production_and_readiness(self):
        self.collect(payload=self.collection_payload(confirmed_uhid="SYNTHETIC-MISMATCH"), expected=409)
        self.collect(payload=self.collection_payload(confirmed_patient_name="Synthetic wrong identity"), expected=409)
        for settings in ({"HMS_ENVIRONMENT": "production"}, {"LABORATORY_SYNTHETIC_ORDERING_ENABLED": False},
                         {"LABORATORY_ORDER_INTEGRATION_MODE": ""}):
            with self.subTest(settings=settings), override_settings(**settings):
                self.tasks(expected=403)
                self.collect(expected=403)
        readiness = self.manage.get(CATALOGUE + "readiness/", HTTP_HOST="localhost")
        self.assertFalse(readiness.data["clinical_operations_available"])

    def test_barcode_lookup_requires_scope_and_post_body(self):
        specimen = self.collect()["specimen"]
        client = client_for(self.nurse)
        response = client.post(SPECIMENS + "lookup/", {"barcode": specimen["barcode"]}, format="json",
                               HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["id"], specimen["id"])
        self.assertEqual(response["Cache-Control"], "private, no-store")
        response = client.post(SPECIMENS + "lookup/", {"barcode": "F" * 24}, format="json",
                               HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC")
        self.assertEqual(response.status_code, 404)
        response = client.post(SPECIMENS + "lookup/", {"barcode": specimen["barcode"]}, format="json",
                               HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="ALT")
        self.assertEqual(response.status_code, 403)
        response = client.get(SPECIMENS + "lookup/", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="CLINIC")
        self.assertEqual(response.status_code, 405)

    def test_labels_keep_barcode_and_audit_reprint(self):
        specimen = self.collect()["specimen"]
        self.label(specimen, reprint=True, expected=409)
        issued = self.label(specimen, key="initial-label")
        reprint = self.label(specimen, revision=2, reprint=True, key="retry-label")
        replay = self.label(specimen, revision=2, reprint=True, key="retry-label")
        self.assertEqual(issued["svg"], reprint["svg"])
        self.assertEqual(replay["event"], reprint["event"])
        self.assertEqual(reprint["barcode"], specimen["barcode"])
        self.assertEqual(reprint["event"]["reason"], "output_failure")
        self.assertTrue(issued["synthetic"])
        self.assertEqual(issued["event"]["actor"], self.nurse.pk)
        self.assertEqual(reprint["event"]["actor"], self.nurse.pk)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.specimen.label_reprinted",
                                                          resource_id=specimen["id"]).exists())
        xml = ElementTree.fromstring(issued["svg"])
        self.assertTrue(xml.tag.endswith("svg"))
        self.assertNotIn(self.patient.uhid, issued["svg"])
        self.assertNotIn(self.patient.name, issued["svg"])
        self.assertNotIn(specimen["id"], issued["svg"])
        self.assertEqual(LabSpecimen.objects.count(), 1)
        self.assertEqual(LabSpecimenEvent.objects.count(), 3)

    def test_collection_prevents_early_cancellation(self):
        self.collect()
        self.order_action(self.order, "request-cancellation", self.doctor, "CLINIC",
                          {"expected_revision": 2, "reason": "entered_in_error"}, expected=409)
        self.order_action(self.order, "cancel", self.technologist, "LAB", {"expected_revision": 2}, expected=409)
        self.assertEqual(LabOrder.objects.get(pk=self.order["id"]).status, LabOrder.Status.IN_PROGRESS)

    def test_mandatory_audit_failure_rolls_back_collection_and_label(self):
        with patch("apps.laboratory.specimen_services.record_security_event", side_effect=RuntimeError("Synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.collect(key="audit-retry")
        self.assertFalse(LabSpecimen.objects.exists())
        self.assertFalse(LabSpecimenAssignment.objects.exists())
        self.assertFalse(LabSpecimenEvent.objects.exists())
        self.assertEqual(LabOrder.objects.get(pk=self.order["id"]).revision, 1)
        self.assertFalse(LabCommandReceipt.objects.filter(command="collect").exists())
        specimen = self.collect(key="audit-retry")["specimen"]
        with patch("apps.laboratory.specimen_services.record_security_event", side_effect=RuntimeError("Synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.label(specimen, key="audit-label")
        self.assertEqual(LabSpecimen.objects.get(pk=specimen["id"]).revision, 1)
        self.label(specimen, key="audit-label")

    def test_database_protects_issued_identity_and_slots(self):
        specimen = self.collect()["specimen"]
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabSpecimen.objects.filter(pk=specimen["id"]).update(barcode="A" * 24)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabSpecimenAssignment.objects.filter(specimen_id=specimen["id"]).update(requirement_id=self.order["id"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabSpecimenEvent.objects.filter(specimen_id=specimen["id"]).update(kind="label_issued")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabSpecimen.objects.create(order_id=self.order["id"], collection_department=self.clinic,
                collector=self.nurse.staff_profile.practitioner, collected_at=timezone.now(), specimen_type="SIM",
                container_type="SIM_VIAL", barcode="B" * 24, created_by=self.nurse)
            with connection.cursor() as cursor:
                cursor.execute("SET CONSTRAINTS laboratory_check_completed_specimen_write IMMEDIATE")


@override_settings(**ORDER_SETTINGS)
class SpecimenConcurrencyTests(SpecimenFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_specimens()

    def send(self, key, *, order=None, payload=None, gate=None):
        close_old_connections()
        try:
            client = client_for(self.nurse)
            if gate:
                gate.wait(timeout=10)
            response = scoped_post(client, ORDERS + f"{(order or self.order)['id']}/collect/",
                                   payload or self.collection_payload(), department="CLINIC", key=key)
            return response.status_code, response.data
        finally:
            connections.close_all()

    def test_concurrent_compatible_assignment_and_same_key_retry(self):
        first = self.shared_test("SYNTH-RACE-A", "DEMO")
        second = self.shared_test("SYNTH-RACE-B", "DEMO")
        order = self.submit(self.payload(versions=[first, second]))
        payload = self.collection_payload(self.task_slots(order))
        gate = Barrier(2, timeout=10)
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = list(pool.map(lambda key: self.send(key, order=order, payload=payload, gate=gate),
                                    ["same", "same"]))
        self.assertEqual(sorted(code for code, _ in replies), [200, 201])
        self.assertEqual(replies[0][1]["specimen"]["id"], replies[1][1]["specimen"]["id"])
        self.assertEqual(LabSpecimenAssignment.objects.filter(specimen__order_id=order["id"]).count(), 2)

        other = self.submit(self.payload(versions=[first, second]))
        payload = self.collection_payload(self.task_slots(other))
        gate = Barrier(2, timeout=10)
        with ThreadPoolExecutor(max_workers=2) as pool:
            competing = list(pool.map(lambda key: self.send(key, order=other, payload=payload, gate=gate),
                                      ["one", "two"]))
        self.assertEqual(sorted(code for code, _ in competing), [201, 409])
        self.assertEqual(LabSpecimenAssignment.objects.filter(specimen__order_id=other["id"]).count(), 2)

    def test_duplicate_barcode_race_retries_without_partial_insert(self):
        other = self.submit()
        gate = Barrier(2, timeout=10)
        second_payload = self.collection_payload(self.task_slots(other))
        with patch("apps.laboratory.specimen_services._barcode", side_effect=["A" * 24, "A" * 24, "B" * 24]):
            with ThreadPoolExecutor(max_workers=2) as pool:
                first = pool.submit(self.send, "first", gate=gate)
                second = pool.submit(self.send, "second", order=other, payload=second_payload, gate=gate)
                replies = [first.result(timeout=15), second.result(timeout=15)]
        self.assertEqual([response[0] for response in replies], [201, 201])
        self.assertEqual(set(LabSpecimen.objects.values_list("barcode", flat=True)), {"A" * 24, "B" * 24})
        self.assertEqual(LabSpecimenAssignment.objects.count(), 2)

    def flag_race(self, action):
        arrived = Event()
        original = order_access._share_lock

        def signal_at_facility(model, pk):
            original(model, pk)
            if model is Facility:
                arrived.set()
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(order_access, "_share_lock", signal_at_facility):
            with transaction.atomic():
                flag = FacilityModule.objects.select_for_update().get(facility=self.facility, module_id="laboratory")
                pending = pool.submit(self.send, "race")
                self.assertTrue(arrived.wait(10), "Collection never reached the module lock")
                action(flag)
            response = pending.result(timeout=10)
        self.assertFalse(LabSpecimen.objects.exists())
        return response

    def test_concurrent_module_disable_wins(self):
        def disable(flag):
            flag.is_enabled = False
            flag.save(update_fields=["is_enabled"])
        response = self.flag_race(disable)
        self.assertEqual(response[0], 403, response[1])

    def test_concurrent_cancellation_request_wins(self):
        def cancel(_):
            self.order_action(self.order, "request-cancellation", self.doctor, "CLINIC",
                              {"expected_revision": 1, "reason": "entered_in_error"})
        response = self.flag_race(cancel)
        self.assertEqual(response[0], 409, response[1])

    def test_concurrent_patient_restriction_wins(self):
        arrived = Event()
        original = order_services._patient

        def signal_at_patient(scope, patient_id):
            arrived.set()
            return original(scope, patient_id)

        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(order_services, "_patient", signal_at_patient):
            with transaction.atomic():
                patient = Patient.objects.select_for_update().get(pk=self.patient.pk)
                pending = pool.submit(self.send, "race")
                self.assertTrue(arrived.wait(10), "Collection never reached the patient lock")
                patient.is_restricted = True
                patient.save(update_fields=["is_restricted"])
            response = pending.result(timeout=10)
        self.assertEqual(response[0], 403, response[1])
        self.assertFalse(LabSpecimen.objects.exists())

    def test_concurrent_role_revocation_wins(self):
        arrived = Event()
        original = order_access._share_lock

        def signal_at_assignment(model, pk):
            if model is RoleAssignment:
                arrived.set()
            original(model, pk)

        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(order_access, "_share_lock", signal_at_assignment):
            with transaction.atomic():
                assignment = RoleAssignment.objects.select_for_update().get(user=self.nurse)
                pending = pool.submit(self.send, "race")
                self.assertTrue(arrived.wait(10), "Collection never reached the role lock")
                assignment.revoked_by = self.manager
                assignment.revoked_at = timezone.now()
                assignment.save(update_fields=["revoked_by", "revoked_at"])
            response = pending.result(timeout=10)
        self.assertEqual(response[0], 403, response[1])
        self.assertFalse(LabSpecimen.objects.exists())

    def test_concurrent_reprint_reuses_one_event_and_barcode(self):
        specimen = self.collect()["specimen"]
        self.label(specimen)
        gate = Barrier(2, timeout=10)

        def send():
            close_old_connections()
            try:
                gate.wait()
                return self.label(specimen, revision=2, reprint=True, key="shared-label")["event"]["id"]
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            replies = [pool.submit(send), pool.submit(send)]
            self.assertEqual(replies[0].result(timeout=15), replies[1].result(timeout=15))
        self.assertEqual(LabSpecimenEvent.objects.filter(kind="label_reprinted").count(), 1)
        self.assertEqual(LabSpecimen.objects.get().barcode, specimen["barcode"])
