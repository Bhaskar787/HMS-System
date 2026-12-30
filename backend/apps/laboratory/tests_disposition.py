"""Synthetic specimen disposition, historical lineage and PostgreSQL races."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier, Event
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.core.models import Department, Facility, FacilityModule, SecurityAuditEvent
from apps.identity.lifecycle_services import _department_details, _facility_details
from apps.identity.models import PractitionerProfile, RoleAssignment, RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient

from . import order_access, order_services
from .models import LabCommandReceipt, LabOrder, LabSpecimen, LabSpecimenAssignment, LabSpecimenEvent
from .tests import client_for, staff
from .tests_orders import ORDER_SETTINGS, ORDERS, scoped_post, synthetic_patient
from .tests_specimens import SPECIMENS, SpecimenFixtures

RECEIVING = "/api/v1/laboratory/receiving/"


class DispositionFixtures(SpecimenFixtures):
    def setup_disposition(self):
        self.setup_specimens()
        PractitionerProfile.objects.create(
            staff=self.technologist.staff_profile, council=PractitionerProfile.Council.NHPC,
            registration_no="SYNTH-DISPOSITION",
        )
        self.sample = self.collect()["specimen"]

    def action(self, operation, revision, *, specimen=None, actor=None, key=None, expected=200, reason=None, department="LAB"):
        specimen = specimen or self.sample
        data = {"expected_revision": revision}
        if reason is not None:
            data["reason"] = reason
        response = scoped_post(client_for(actor or self.technologist), f"{SPECIMENS}{specimen['id']}/{operation}/",
                               data, department=department, key=key)
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def doctor_order(self, order=None):
        row = order or self.order
        response = client_for(self.doctor).get(f"{ORDERS}{row['id']}/?scope=clinical", HTTP_HOST="localhost",
                                             HTTP_X_DEPARTMENT_CODE="CLINIC")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def lookup(self, specimen, *, actor=None, department="LAB", scope="receiving", expected=200):
        response = client_for(actor or self.technologist).post(
            SPECIMENS + "lookup/", {"barcode": specimen["barcode"], "scope": scope}, format="json",
            HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE=department,
        )
        self.assertEqual(response.status_code, expected, response.data)
        return response.data


@override_settings(**ORDER_SETTINGS)
class SpecimenDispositionTests(DispositionFixtures, TestCase):
    def setUp(self):
        self.setup_disposition()

    def test_barcode_and_receipt_do_not_accept(self):
        scanned = self.lookup(self.sample)
        self.assertTrue(scanned["receiving_eligible"])
        self.assertEqual(scanned["assignments"][0]["expected_specimen_type"], "SIM")
        self.assertFalse(self.doctor_order()["specimen_ready"])
        self.action("accept", 1, expected=409)
        received = self.action("receive", 1, key="receive")
        self.assertEqual(received["event"]["previous_status"], "collected")
        self.assertEqual(received["event"]["new_status"], "received")
        self.assertEqual(received["event"]["location"], self.lab.pk)
        self.assertFalse(self.doctor_order()["items"][0]["ready_for_testing"])
        self.assertFalse(self.lookup(self.sample)["receiving_eligible"])
        self.assertEqual(self.action("receive", 1, key="receive")["event"]["id"], received["event"]["id"])
        accepted = self.action("accept", 2)
        self.assertEqual(accepted["event"]["new_status"], "accepted")
        order = self.doctor_order()
        self.assertTrue(order["items"][0]["ready_for_testing"])
        self.assertTrue(order["specimen_ready"])
        self.assertEqual(order["status"], "in_progress")
        self.action("receive", 3, expected=409)
        self.action("reject", 3, reason="synthetic_rejection", expected=409)

    def test_rejection_recollection_and_replacement_lineage(self):
        self.action("receive", 1)
        self.action("reject", 2, expected=400)
        self.action("reject", 2, reason="clinical", expected=400)
        rejected = self.action("reject", 2, reason="synthetic_rejection")
        a = rejected["specimen"]["assignments"][0]
        self.assertEqual(a["deactivated_by_id"], rejected["event"]["id"])
        self.assertFalse(self.doctor_order()["specimen_ready"])
        self.assertEqual(self.tasks()["count"], 0)
        self.lookup(self.sample, expected=404)
        request = self.action("recollect", 3, key="redo")
        self.assertEqual(self.action("recollect", 3, key="redo")["event"]["id"], request["event"]["id"])
        self.action("recollect", 4, expected=409)
        self.assertEqual(LabSpecimen.objects.count(), 1)
        slots = self.task_slots(self.order)
        self.assertEqual(slots[0]["replaces_assignment_id"], a["id"])
        fresh = self.collect(payload=self.collection_payload(slots, revision=request["specimen"]["order_revision"]))["specimen"]
        self.assertNotEqual(fresh["barcode"], self.sample["barcode"])
        self.assertEqual(fresh["assignments"][0]["replaces_id"], a["id"])
        self.assertEqual(LabSpecimen.objects.get(pk=self.sample["id"]).status, "rejected")
        self.assertTrue(LabSpecimenAssignment.objects.filter(pk=a["id"], deactivated_by_id=rejected["event"]["id"]).exists())
        self.assertEqual(LabSpecimenAssignment.objects.filter(deactivated_by__isnull=True).count(), 1)
        self.assertFalse(self.doctor_order()["specimen_ready"])
        self.action("receive", 1, specimen=fresh)
        self.action("accept", 2, specimen=fresh)
        self.assertTrue(self.doctor_order()["specimen_ready"])

    def test_invalidation_affects_every_shared_assignment_and_leaves_other_samples(self):
        one = self.shared_test("SYNTH-COMMON1", "DEMO")
        two = self.shared_test("SYNTH-COMMON2", "DEMO")
        order = self.submit(self.payload(versions=[one, two, self.test]))
        slots = self.task_slots(order)
        shared = self.collect(order=order, payload=self.collection_payload(slots[:2]))["specimen"]
        separate = self.collect(order=order, payload=self.collection_payload(slots[2:], revision=2))["specimen"]
        for sample in (shared, separate):
            self.action("receive", 1, specimen=sample)
            self.action("accept", 2, specimen=sample)
        self.assertTrue(self.doctor_order(order)["specimen_ready"])
        self.action("invalidate", 3, specimen=shared, expected=400)
        result = self.action("invalidate", 3, specimen=shared, reason="synthetic_invalidation")
        self.assertEqual({row["deactivated_by_id"] for row in result["specimen"]["assignments"]}, {result["event"]["id"]})
        self.assertEqual(LabSpecimen.objects.get(pk=separate["id"]).status, "accepted")
        self.assertEqual([item["ready_for_testing"] for item in self.doctor_order(order)["items"]], [False, False, True])
        self.action("recollect", 4, specimen=shared)
        self.assertEqual(len(self.task_slots(order)), 2)
        self.assertFalse(self.doctor_order(order)["specimen_ready"])

    def test_receiving_worklist_and_historical_custody_are_scoped(self):
        client = client_for(self.technologist)
        response = client.get(RECEIVING + "?page_size=1", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["count"], 1)
        self.action("receive", 1)
        self.action("reject", 2, reason="synthetic_rejection")
        row = client.get(RECEIVING + "?status=rejected", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB")
        self.assertEqual(row.data["results"][0]["id"], self.sample["id"])
        history = f"{SPECIMENS}{self.sample['id']}/history/"
        response = client.get(history, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB")
        self.assertEqual([event["kind"] for event in response.data["results"]], ["collected", "received", "rejected"])
        self.assertEqual(response["Cache-Control"], "private, no-store")
        self.assertEqual(client_for(self.nurse).get(history, HTTP_HOST="localhost",
                                                   HTTP_X_DEPARTMENT_CODE="CLINIC").status_code, 403)
        self.lookup({**self.sample, "barcode": "F" * 24}, expected=404)

    def test_permission_qualification_scope_and_production(self):
        self.action("receive", 1, actor=self.nurse, department="CLINIC", expected=403)
        self.action("receive", 1, actor=self.manager, expected=403)
        self.action("receive", 1, actor=staff(self.facility, None, "synth-admin", superuser=True), expected=403)
        other = staff(self.facility, "Lab technologist", "other-lab", scope=self.alt, clinical=True)
        PractitionerProfile.objects.filter(staff__user=other).update(council="NHPC")
        self.lookup(self.sample, actor=other, department="ALT", expected=404)
        remote = self.facility.__class__.objects.create(code="Z01", group_code="Z01", name="Synthetic remote")
        dept = Department.objects.create(facility=remote, name="Synthetic remote laboratory", code="LAB")
        remote_actor = staff(remote, "Pathologist", "remote-pathologist", scope=dept, clinical=True)
        self.lookup(self.sample, actor=remote_actor, expected=404)
        self.action("receive", 1, actor=remote_actor, expected=404)
        with override_settings(HMS_ENVIRONMENT="production"):
            self.action("receive", 1, expected=403)
        PractitionerProfile.objects.filter(staff__user=self.technologist).update(valid_until=timezone.localdate() - timedelta(days=1))
        self.action("receive", 1, expected=403)

    def test_patient_restriction_and_merge_protect_disposition(self):
        self.patient.is_restricted = True
        self.patient.save(update_fields=["is_restricted"])
        self.lookup(self.sample, expected=404)
        self.action("receive", 1, expected=404)
        with self.assertRaises(IntegrityError), transaction.atomic():
            target = synthetic_patient(self.facility, 2, proof=False)
            self.patient.status = Patient.Status.MERGED
            self.patient.merged_into = target
            self.patient.save(update_fields=["status", "merged_into"])
        self.assertEqual(LabSpecimen.objects.get(pk=self.sample["id"]).status, "collected")

    def test_customized_grants_and_revocation_remain_effective(self):
        group = Group.objects.get(name="Lab technologist")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.manager)
        permission = RolePermission.objects.get(group=group, permission__code="laboratory.specimen_disposition")
        permission.delete()
        sync_rbac()
        self.assertFalse(RolePermission.objects.filter(group=group, permission__code="laboratory.specimen_disposition").exists())
        self.action("receive", 1, expected=403)
        assignment = RoleAssignment.objects.get(user=self.pathologist)
        assignment.revoked_at = timezone.now()
        assignment.revoked_by = self.manager
        assignment.save(update_fields=["revoked_at", "revoked_by"])
        self.action("receive", 1, actor=self.pathologist, expected=403)

    def test_audit_failure_rolls_back_terminal_state_and_assignments(self):
        self.action("receive", 1)
        order_revision = LabOrder.objects.get(pk=self.order["id"]).revision
        with patch("apps.laboratory.specimen_services.record_security_event", side_effect=RuntimeError("Synthetic audit failure")):
            with self.assertRaises(RuntimeError):
                self.action("reject", 2, reason="synthetic_rejection", key="audit")
        self.assertEqual(LabSpecimen.objects.get(pk=self.sample["id"]).status, "received")
        self.assertEqual(LabOrder.objects.get(pk=self.order["id"]).revision, order_revision)
        self.assertTrue(LabSpecimenAssignment.objects.filter(specimen_id=self.sample["id"], deactivated_by__isnull=True).exists())
        self.assertFalse(LabCommandReceipt.objects.filter(key="audit").exists())
        self.action("reject", 2, reason="synthetic_rejection", key="audit")
        event = SecurityAuditEvent.objects.get(action="laboratory.specimen.rejected")
        self.assertEqual(event.metadata["reason_code"], "synthetic_rejection")
        self.assertNotIn(self.sample["barcode"], str(event.metadata))


@override_settings(**ORDER_SETTINGS)
class DispositionConcurrencyTests(DispositionFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_disposition()

    def send(self, operation, version, key, *, gate=None, **extra):
        close_old_connections()
        try:
            client = client_for(self.technologist)
            if gate:
                gate.wait(timeout=10)
            return scoped_post(client, f"{SPECIMENS}{self.sample['id']}/{operation}/",
                               {"expected_revision": version, **extra}, department="LAB", key=key)
        finally:
            connections.close_all()

    def parallel(self, commands):
        barrier = Barrier(2, timeout=10)
        with ThreadPoolExecutor(max_workers=2) as pool:
            work = [pool.submit(self.send, operation, revision, key, gate=barrier, **extra)
                    for operation, revision, key, extra in commands]
            return [future.result(timeout=15) for future in work]

    def test_simultaneous_receipt_replays_one_event(self):
        first, second = self.parallel([("receive", 1, "same", {})] * 2)
        self.assertEqual([first.status_code, second.status_code], [200, 200])
        self.assertEqual(first.data["event"]["id"], second.data["event"]["id"])
        self.assertEqual(LabSpecimenEvent.objects.filter(kind="received").count(), 1)

    def test_simultaneous_accept_and_reject_commit_once(self):
        self.action("receive", 1)
        rows = self.parallel([("accept", 2, "accept", {}), ("reject", 2, "reject", {"reason": "synthetic_rejection"})])
        self.assertEqual(sorted(row.status_code for row in rows), [200, 409])
        sample = LabSpecimen.objects.get(pk=self.sample["id"])
        self.assertIn(sample.status, ("accepted", "rejected"))
        self.assertEqual(sample.events.filter(kind__in=["accepted", "rejected"]).count(), 1)

    def test_duplicate_recollection_has_one_effect(self):
        self.action("receive", 1)
        self.action("reject", 2, reason="synthetic_rejection")
        replies = self.parallel([("recollect", 3, "one", {}), ("recollect", 3, "two", {})])
        self.assertEqual(sorted(row.status_code for row in replies), [200, 409])
        self.assertEqual(len(self.task_slots(self.order)), 1)
        self.assertEqual(LabSpecimenEvent.objects.filter(kind="recollection_requested").count(), 1)

    def test_recollection_racing_stale_collection_rechecks_order_revision(self):
        self.action("receive", 1)
        result = self.action("reject", 2, reason="synthetic_rejection")
        stale = self.collection_payload(revision=result["specimen"]["order_revision"])
        ready = Barrier(2, timeout=10)

        def collect():
            close_old_connections()
            try:
                client = client_for(self.nurse)
                ready.wait(timeout=10)
                return scoped_post(client, ORDERS + f"{self.order['id']}/collect/", stale, department="CLINIC")
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            request = pool.submit(self.send, "recollect", 3, "recollect", gate=ready)
            collection = pool.submit(collect)
            self.assertEqual(request.result(timeout=15).status_code, 200)
            self.assertEqual(collection.result(timeout=15).status_code, 409)
        self.assertEqual(LabSpecimen.objects.count(), 1)

    def test_readiness_sees_committed_assignments_during_invalidation(self):
        self.action("receive", 1)
        self.action("accept", 2)
        wrote, release = Event(), Event()
        from . import specimen_disposition
        original = specimen_disposition._audit_event

        def pause(*args, **kwargs):
            row = original(*args, **kwargs)
            wrote.set()
            release.wait(timeout=10)
            return row
        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(specimen_disposition, "_audit_event", pause):
            pending = pool.submit(self.send, "invalidate", 3, "invalidate", reason="synthetic_invalidation")
            try:
                self.assertTrue(wrote.wait(timeout=10))
                self.assertTrue(self.doctor_order()["specimen_ready"])
            finally:
                release.set()
            self.assertEqual(pending.result(timeout=15).status_code, 200)
        self.assertFalse(self.doctor_order()["specimen_ready"])

    def test_scope_and_patient_revocations_win_waiting_writes(self):
        for model, lock, signal, mutate in (
            (RoleAssignment, lambda: RoleAssignment.objects.select_for_update().get(user=self.technologist),
             order_access, lambda row: self.revoke(row)),
            (Patient, lambda: Patient.objects.select_for_update().get(pk=self.patient.pk),
             order_services, lambda row: self.restrict(row)),
        ):
            with self.subTest(model=model):
                # Each writer initially has authority. Reverse only the synthetic role
                # fixture's revocation by adding a new assignment for the second race.
                if model is Patient:
                    old = RoleAssignment.objects.get(user=self.technologist, revoked_at__isnull=False)
                    RoleAssignment.objects.create(user=self.technologist, group=old.group, facility=old.facility,
                                                  department=old.department, valid_from=timezone.localdate())
                arrived = Event()
                helper = "_patient" if model is Patient else "_share_lock"
                original = getattr(signal, helper)

                def observed(*args, **kwargs):
                    if model is Patient or args[0] is model:
                        arrived.set()
                    return original(*args, **kwargs)

                with ThreadPoolExecutor(max_workers=1) as pool, patch.object(signal, helper, observed):
                    with transaction.atomic():
                        row = lock()
                        pending = pool.submit(self.send, "receive", 1, "revocation")
                        self.assertTrue(arrived.wait(timeout=10))
                        mutate(row)
                    self.assertEqual(pending.result(timeout=15).status_code, 403)
                self.assertEqual(LabSpecimen.objects.get(pk=self.sample["id"]).status, "collected")

    def test_module_disable_serializes_against_receipt(self):
        arrived = Event()
        original = order_access._share_lock

        def signal(*args):
            original(*args)
            if args[0] is self.facility.__class__:
                arrived.set()

        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(order_access, "_share_lock", signal):
            with transaction.atomic():
                flag = FacilityModule.objects.select_for_update().get(facility=self.facility, module_id="laboratory")
                pending = pool.submit(self.send, "receive", 1, "disable")
                self.assertTrue(arrived.wait(timeout=10))
                flag.is_enabled = False
                flag.save(update_fields=["is_enabled"])
            self.assertEqual(pending.result(timeout=15).status_code, 403)

    def test_lifecycle_blockers_and_scope_recheck_under_locks(self):
        self.assertIn(self.order["id"], _department_details(self.lab, "deactivate")["rows"]["unresolved_laboratory_orders"])
        self.assertIn(self.order["id"], _facility_details(self.facility, "deactivate")["rows"]["unresolved_laboratory_orders"])
        for model, row_id in ((Department, self.lab.pk), (Facility, self.facility.pk)):
            with self.subTest(model=model):
                arrived = Event()
                original = order_access._share_lock

                def signal(target, key):
                    if target is model and key == row_id:
                        arrived.set()
                    original(target, key)

                with ThreadPoolExecutor(max_workers=1) as pool, patch.object(order_access, "_share_lock", signal):
                    with transaction.atomic():
                        row = model.objects.select_for_update().get(pk=row_id)
                        pending = pool.submit(self.send, "receive", 1, "lifecycle")
                        self.assertTrue(arrived.wait(timeout=10))
                        # Simulate scope loss to verify transaction-time denial even
                        # though normal deactivation already blocks this active order.
                        row.is_active = False
                        row.save(update_fields=["is_active"])
                    self.assertEqual(pending.result(timeout=15).status_code, 403)
                model.objects.filter(pk=row_id).update(is_active=True)
        self.assertEqual(LabSpecimen.objects.get(pk=self.sample["id"]).status, "collected")

    def revoke(self, row):
        row.revoked_by, row.revoked_at = self.manager, timezone.now()
        row.save(update_fields=["revoked_by", "revoked_at"])

    @staticmethod
    def restrict(row):
        row.is_restricted = True
        row.save(update_fields=["is_restricted"])
