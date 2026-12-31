"""C4A3A integration tests using fictitious catalogue and patient fixtures."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from threading import Barrier, Event
from unittest.mock import patch
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import IntegrityError, close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase, override_settings
from django.utils import timezone

from apps.core.models import Department, Facility, FacilityModule, NumberSeries, SecurityAuditEvent
from apps.identity.lifecycle_services import _department_details, _facility_details, _staff_details
from apps.identity.models import RoleAssignment, RolePermission, RolePermissionCustomization
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient, PatientContact, PatientDepartmentAccessGrant, PatientDepartmentAccessRequest
from apps.patients.uhid import format_uhid
from apps.portal.models import PatientAccount, SyntheticPortalProvenance
from apps.portal.otp import keyed
from apps.portal.tests_helpers import OTP_TEST_KEY

from . import order_access
from .models import LabCommandReceipt, LabOrder, LabOrderedTest, LabTestVersion
from .tests import client_for, definition, staff

ORDERS = "/api/v1/laboratory/orders/"
CATALOGUE = "/api/v1/laboratory/catalogue/"
ORDER_SETTINGS = {
    "HMS_ENVIRONMENT": "test",
    "DEBUG": True,
    "ALLOWED_HOSTS": ["localhost", "127.0.0.1"],
    "PORTAL_DEV_OTP_ISOLATED": True,
    "PORTAL_DEV_OTP_ALLOW_HMS_DB": False,
    "PORTAL_DEV_OTP_PHONES": ["9800000001", "9800000002", "9800000003"],
    "PORTAL_OTP_HMAC_KEY": OTP_TEST_KEY,
    "LABORATORY_SYNTHETIC_ORDERING_ENABLED": True,
    "LABORATORY_ORDER_INTEGRATION_MODE": "synthetic_disabled",
    "LABORATORY_PERFORMING_DEPARTMENTS": ["A01:LAB", "A01:ALT", "Z01:LAB"],
}


def synthetic_patient(facility, number, *, proof=True):
    patient = Patient.objects.create(
        registered_facility=facility, uhid=format_uhid(facility.group_code, number), name="Synthetic lab patient",
        dob=date(1990, 1, 1), sex="U",
    )
    if proof:
        phone = f"980000000{number}"
        user = get_user_model().objects.create_user(username=f"synthetic-lab-patient-{number}")
        PatientContact.objects.create(patient=patient, kind="mobile", value=phone, is_primary=True)
        account = PatientAccount.objects.create(user=user, patient=patient, phone=phone, consent_at=timezone.now())
        SyntheticPortalProvenance.objects.create(account=account, phone_digest=keyed("synthetic-provenance", phone))
    return patient


def scoped_post(client, path, data, *, department, key=None, **extra):
    return client.post(path, data, format="json", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE=department,
                       HTTP_IDEMPOTENCY_KEY=str(key or uuid4()), **extra)


class OrderFixtures:
    def setup_lab(self):
        self.facility = Facility.objects.create(code="A01", name="Synthetic hospital", group_code="A01")
        self.clinic = Department.objects.create(facility=self.facility, code="CLINIC", name="Synthetic clinic", is_clinical=True)
        self.lab = Department.objects.create(facility=self.facility, code="LAB", name="Synthetic lab", is_clinical=True)
        self.alt = Department.objects.create(facility=self.facility, code="ALT", name="Synthetic alternate lab", is_clinical=True)
        sync_rbac()
        self.manager = staff(self.facility, "Hospital administrator", "lab-manager")
        self.pathologist = staff(self.facility, "Pathologist", "lab-pathologist", clinical=True)
        self.doctor = staff(self.facility, "Doctor", "lab-doctor", clinical=True, home=self.alt)
        self.technologist = staff(self.facility, "Lab technologist", "lab-tech", scope=self.lab)
        self.patient = synthetic_patient(self.facility, 1)
        self.manage = client_for(self.manager)
        self.approve = client_for(self.pathologist)
        category = self.manage.post(CATALOGUE + "categories/", {"code": "SYNTH", "name": "Synthetic"}, format="json",
                                    HTTP_HOST="localhost")
        self.assertEqual(category.status_code, 201, category.data)
        self.category_id = category.data["id"]
        self.test = self.make_test("SYNTH-A")
        self.grant_patient(self.lab)

    def grant_patient(self, department, patient=None):
        patient = patient or self.patient
        now = timezone.now()
        purpose = PatientDepartmentAccessRequest.Purpose.CARE_COORDINATION
        request = PatientDepartmentAccessRequest.objects.create(
            facility=self.facility, patient=patient, department=department, requester=self.manager,
            purpose=purpose, requested_expires_at=now + timedelta(days=1), expires_at=now + timedelta(hours=1),
            status="approved", decided_by=self.pathologist, decided_at=now, decision_reason="appropriate_access",
        )
        return PatientDepartmentAccessGrant.objects.create(
            facility=self.facility, patient=patient, department=department, request=request,
            issued_by=self.pathologist, issued_at=now, expires_at=now + timedelta(days=1), purpose=purpose,
        )

    def make_test(self, code, *, department=None, published=True, members=None):
        if members is None:
            draft = definition(self.category_id, (department or self.lab).pk)
            kind = "single"
        else:
            draft = {"name": "Synthetic panel", "category_id": self.category_id,
                     "department_id": (department or self.lab).pk, "members": members}
            kind = "panel"
        response = self.manage.post(CATALOGUE + "tests/", {"code": code, "kind": kind, "draft": draft},
                                    format="json", HTTP_HOST="localhost")
        self.assertEqual(response.status_code, 201, response.data)
        if not published:
            return response.data
        row = response.data
        response = self.approve.post(CATALOGUE + f"versions/{row['id']}/publish/", {
            "expected_revision": row["revision"], "effective_from": timezone.localdate(),
        }, format="json", HTTP_HOST="localhost")
        self.assertEqual(response.status_code, 200, response.data)
        return response.data

    def retire(self, row):
        response = self.approve.post(CATALOGUE + f"versions/{row['id']}/retire/", {
            "expected_revision": row["revision"], "effective_until": timezone.localdate(), "reason": "superseded",
        }, format="json", HTTP_HOST="localhost")
        self.assertEqual(response.status_code, 200, response.data)

    def payload(self, *, versions=None, patient=None):
        return {
            "patient_id": str((patient or self.patient).pk),
            "tests": [{"test_version_id": test["id"]} for test in (versions or [self.test])],
        }

    def submit(self, payload=None, *, key=None, doctor=None, department="CLINIC", expected=201, **extra):
        response = scoped_post(client_for(doctor or self.doctor), ORDERS, payload or self.payload(),
                               department=department, key=key, **extra)
        self.assertEqual(response.status_code, expected, response.data)
        return response.data

    def order_action(self, row, action, actor, department, payload, *, expected=200, key=None):
        response = scoped_post(client_for(actor), ORDERS + f"{row['id']}/{action}/", payload,
                               department=department, key=key)
        self.assertEqual(response.status_code, expected, response.data)
        return response.data


@override_settings(**ORDER_SETTINGS)
class OrderTests(OrderFixtures, TestCase):
    def setUp(self):
        self.setup_lab()

    @patch("apps.laboratory.order_access.require_synthetic_environment")
    def test_orderable_tests_require_doctor_order_authority(self, environment_gate):
        url = ORDERS + "orderable-tests/"
        doctor = client_for(self.doctor)
        headers = {"HTTP_HOST": "localhost", "HTTP_X_DEPARTMENT_CODE": "CLINIC"}
        response = doctor.get(url, **headers)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIn(self.test["id"], [row["id"] for row in response.data["results"]])
        self.assertEqual(doctor.get(url + "?code=UNKNOWN", **headers).data["count"], 0)
        self.assertEqual(client_for(self.technologist).get(
            url, HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB").status_code, 403)
        self.assertEqual(doctor.get(url, HTTP_HOST="localhost").status_code, 403)
        self.retire(self.test)
        self.assertEqual(doctor.get(url, **headers).data["count"], 0)

    def test_exact_pinning_and_intentional_repeat(self):
        second = self.make_test("SYNTH-B")
        row = self.submit(self.payload(versions=[self.test, second, self.test]))
        self.assertEqual(row["accession"], "LIS-A01-00000001")
        self.assertEqual(row["patient"], str(self.patient.pk))
        self.assertEqual([r["test_version"] for r in row["items"]], [self.test["id"], second["id"], self.test["id"]])
        self.assertEqual([r["position"] for r in row["items"]], [1, 2, 3])
        self.assertEqual(row["source"], "synthetic")
        self.assertEqual(row["requesting_department"], self.clinic.pk)
        self.assertEqual(row["performing_department"], self.lab.pk)

    def test_panel_expansion_and_optional_selection(self):
        second = self.make_test("SYNTH-B")
        panel = self.make_test("SYNTH-PANEL", members=[
            {"member_version_id": self.test["id"], "position": 2, "required": True},
            {"member_version_id": second["id"], "position": 1, "required": False},
        ])
        payload = self.payload(versions=[panel, self.test])
        implicit = self.submit(payload)
        self.assertEqual([row["test_version"] for row in implicit["items"]], [panel["id"], self.test["id"], self.test["id"]])
        payload["tests"][0]["optional_member_version_ids"] = [second["id"]]
        row = self.submit(payload)
        self.assertEqual([item["kind"] for item in row["items"]], ["panel", "test", "test", "test"])
        self.assertEqual([item["test_version"] for item in row["items"]], [panel["id"], second["id"], self.test["id"], self.test["id"]])
        self.assertEqual(row["items"][1]["parent"], row["items"][0]["id"])
        self.assertIsNotNone(row["items"][1]["panel_member"])
        self.assertIsNone(row["items"][3]["parent"])
        for invalid in ([self.test["id"]], [str(uuid4())], [second["id"], second["id"]]):
            payload["tests"][0]["optional_member_version_ids"] = invalid
            self.submit(payload, expected=400)

    def test_version_conflicts_and_multi_lab_routes(self):
        draft = self.make_test("SYNTH-DRAFT", published=False)
        self.submit(self.payload(versions=[draft]), expected=409)
        alt = self.make_test("SYNTH-ALT", department=self.alt)
        self.submit(self.payload(versions=[self.test, alt]), expected=400)
        first = self.submit()
        self.retire(self.test)
        self.submit(expected=409)
        self.assertEqual(LabOrderedTest.objects.get(order_id=first["id"]).test_version_id, LabTestVersion.objects.get(pk=self.test["id"]).pk)
        self.assertEqual(NumberSeries.objects.get(scope="A01", series_type="LIS_ACCESSION").current_value, 1)

    def test_replay_rechecks_authority_but_keeps_issued_version(self):
        row = self.submit(key="stable")
        self.retire(self.test)
        replay = self.submit(key="stable", expected=200)
        self.assertEqual(replay["id"], row["id"])
        self.submit({**self.payload(), "priority": "urgent"}, key="stable", expected=409)
        with override_settings(LABORATORY_SYNTHETIC_ORDERING_ENABLED=False):
            self.submit(key="stable", expected=403)
        self.assertEqual(LabOrder.objects.count(), 1)

    def test_readiness_and_production_fail_closed(self):
        readiness = client_for(self.doctor).get(CATALOGUE + "readiness/", HTTP_HOST="localhost")
        self.assertEqual(readiness.data["state"], "catalogue_approved")
        self.assertFalse(readiness.data["clinical_operations_available"])
        for settings in (
            {"HMS_ENVIRONMENT": "production"},
            {"LABORATORY_ORDER_INTEGRATION_MODE": ""},
            {"LABORATORY_SYNTHETIC_ORDERING_ENABLED": False},
            {"PORTAL_DEV_OTP_ISOLATED": False},
            {"PORTAL_DEV_OTP_ALLOW_HMS_DB": True},
            {"DEBUG": False},
        ):
            with self.subTest(settings=settings), override_settings(**settings):
                self.submit(expected=403)
        self.submit(REMOTE_ADDR="192.0.2.1", expected=403)
        self.submit({**self.payload(), "synthetic": True}, expected=400)
        self.submit({**self.payload(), "placed_by": self.manager.pk}, expected=400)
        self.assertEqual(LabOrder.objects.count(), 0)

    def test_doctor_eligibility_role_module_and_superuser(self):
        superuser = staff(self.facility, None, "lab-system", superuser=True)
        self.submit(doctor=superuser, expected=403)
        self.submit(doctor=self.manager, expected=403)
        inactive_practitioner = staff(self.facility, "Doctor", "lab-no-registration")
        self.submit(doctor=inactive_practitioner, expected=403)
        assignment = RoleAssignment.objects.get(user=self.doctor)
        assignment.revoked_at = timezone.now()
        assignment.revoked_by = self.manager
        assignment.save(update_fields=["revoked_at", "revoked_by"])
        self.submit(expected=403)
        FacilityModule.objects.filter(facility=self.facility, module_id="laboratory").update(is_enabled=False)
        reply = client_for(self.technologist).get(ORDERS + "?scope=worklist", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB")
        self.assertEqual(reply.status_code, 403)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.order.authorization_denied").exists())

    def test_patient_scope_department_access_and_canonical_visibility(self):
        scoped = staff(self.facility, "Doctor", "lab-scoped-doctor", scope=self.clinic, clinical=True)
        self.submit(doctor=scoped, department="ALT", expected=403)
        self.submit(doctor=scoped, expected=403)
        self.grant_patient(self.clinic)
        self.submit(doctor=scoped)
        real_like = synthetic_patient(self.facility, 2, proof=False)
        self.submit(self.payload(patient=real_like), expected=403)
        self.patient.is_restricted = True
        self.patient.save(update_fields=["is_restricted"])
        self.submit(expected=403)
        self.patient.is_restricted = False
        self.patient.status = Patient.Status.MERGED
        self.patient.merged_into = real_like
        self.patient.save(update_fields=["is_restricted", "status", "merged_into"])
        self.submit(expected=403)
        response = client_for(self.technologist).get(ORDERS + "?scope=worklist", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB")
        self.assertEqual(response.data["count"], 0)

    def test_cross_facility_patient_and_catalogue_ids(self):
        remote = Facility.objects.create(code="Z01", name="Synthetic remote", group_code="Z01")
        lab = Department.objects.create(facility=remote, code="LAB", name="Remote synthetic lab", is_clinical=True)
        remote_manager = staff(remote, "Hospital administrator", "remote-lab-manager")
        remote_pathologist = staff(remote, "Pathologist", "remote-lab-approver", clinical=True)
        remote_patient = synthetic_patient(remote, 3)
        self.submit(self.payload(patient=remote_patient), expected=403)
        category = client_for(remote_manager).post(CATALOGUE + "categories/", {"code": "SYNTH", "name": "Synthetic"},
                                                  format="json", HTTP_HOST="localhost")
        draft = client_for(remote_manager).post(CATALOGUE + "tests/", {"code": "SYNTH", "kind": "single",
            "draft": definition(category.data["id"], lab.pk)}, format="json", HTTP_HOST="localhost")
        self.assertEqual(draft.status_code, 201, draft.data)
        published = client_for(remote_pathologist).post(CATALOGUE + f"versions/{draft.data['id']}/publish/",
            {"expected_revision": 1, "effective_from": timezone.localdate()}, format="json", HTTP_HOST="localhost")
        self.assertEqual(published.status_code, 200, published.data)
        self.submit(self.payload(versions=[published.data]), expected=409)

    def test_lists_and_details_are_scoped_and_paginated(self):
        urgent = self.submit({**self.payload(), "priority": "urgent"})
        another_doctor = staff(self.facility, "Doctor", "lab-other-doctor", clinical=True)
        self.submit(doctor=another_doctor)
        client = client_for(self.doctor)
        self.assertEqual(client.get(ORDERS + "?scope=clinical", HTTP_HOST="localhost",
                                    HTTP_X_DEPARTMENT_CODE="CLINIC").data["count"], 1)
        lab_client = client_for(self.technologist)
        response = lab_client.get(ORDERS + "?scope=worklist&page_size=1", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB")
        self.assertEqual(response.data["count"], 2)
        self.assertEqual(len(response.data["results"]), 1)
        self.assertIsNotNone(response.data["next"])
        self.assertEqual(response["Cache-Control"], "private, no-store")
        response = lab_client.get(ORDERS + "?scope=worklist&priority=urgent", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="LAB")
        self.assertEqual(response.data["results"][0]["id"], urgent["id"])
        reply = client_for(another_doctor).get(ORDERS + f"{urgent['id']}/?scope=clinical", HTTP_HOST="localhost",
                                               HTTP_X_DEPARTMENT_CODE="CLINIC")
        self.assertEqual(reply.status_code, 404)
        result = lab_client.get(ORDERS + f"{urgent['id']}/?scope=worklist", HTTP_HOST="localhost", HTTP_X_DEPARTMENT_CODE="ALT")
        self.assertEqual(result.status_code, 403)

    def test_early_cancellation_preserves_identity_and_audit(self):
        order = self.submit()
        self.order_action(order, "cancel", self.technologist, "LAB", {"expected_revision": 1}, expected=409)
        self.order_action(order, "request-cancellation", self.doctor, "CLINIC",
                          {"expected_revision": 0, "reason": "entered_in_error"}, expected=400)
        pending = self.order_action(order, "request-cancellation", self.doctor, "CLINIC",
                                    {"expected_revision": 1, "reason": "entered_in_error"}, key="cancel-request")
        self.assertEqual(pending["status"], "cancellation_requested")
        self.order_action(pending, "cancel", self.technologist, "LAB", {"expected_revision": 1}, expected=409)
        final = self.order_action(pending, "cancel", self.technologist, "LAB", {"expected_revision": 2}, key="cancel")
        self.assertEqual(final["status"], "cancelled")
        self.assertEqual(final["accession"], order["accession"])
        retry = self.order_action(pending, "cancel", self.technologist, "LAB", {"expected_revision": 2}, key="cancel")
        self.assertEqual(retry, final)
        self.assertEqual(self.submit()["accession"], "LIS-A01-00000002")
        self.assertEqual(LabOrderedTest.objects.filter(order_id=order["id"]).count(), 1)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="laboratory.order.cancelled", resource_id=order["id"]).exists())

    def test_patient_grant_revocation_blocks_lab_access(self):
        order = self.submit()
        pending = self.order_action(order, "request-cancellation", self.doctor, "CLINIC",
                                    {"expected_revision": 1, "reason": "duplicate_request"})
        grant = PatientDepartmentAccessGrant.objects.get(patient=self.patient, department=self.lab)
        grant.closed_at, grant.closure, grant.closed_by = timezone.now(), "revoked", self.manager
        grant.save()
        self.order_action(pending, "cancel", self.technologist, "LAB", {"expected_revision": 2}, expected=404)
        self.assertEqual(LabOrder.objects.get(pk=order["id"]).revision, 2)

    def test_lifecycle_dependencies_and_numbering_history(self):
        row = self.submit()
        self.assertIn(row["id"], _facility_details(self.facility, "deactivate")["rows"]["unresolved_laboratory_orders"])
        self.assertIn(row["id"], _department_details(self.clinic, "deactivate")["rows"]["unresolved_laboratory_orders"])
        self.assertIn(row["id"], _department_details(self.lab, "deactivate")["rows"]["unresolved_laboratory_orders"])
        self.assertIn(row["id"], _staff_details(self.doctor.staff_profile, "depart")["rows"]["unresolved_laboratory_orders"])
        with self.assertRaises(IntegrityError), transaction.atomic():
            Facility.objects.filter(pk=self.facility.pk).update(code="A02")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabOrder.objects.filter(pk=row["id"]).update(accession="CHANGED")
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabOrderedTest.objects.filter(order_id=row["id"]).update(position=7)
        with self.assertRaises(IntegrityError), transaction.atomic():
            LabCommandReceipt.objects.filter(order_id=row["id"]).update(key="changed")
        self.assertEqual(LabOrder.objects.get(pk=row["id"]).accession, row["accession"])

    def test_failed_items_or_mandatory_audit_rollback_numbering(self):
        for operation in ("_create_items", "record_security_event"):
            with patch(f"apps.laboratory.order_services.{operation}", side_effect=RuntimeError("Synthetic failure")):
                with self.assertRaises(RuntimeError):
                    self.submit(key=operation)
            self.assertFalse(NumberSeries.objects.filter(scope="A01", series_type="LIS_ACCESSION").exists())
            self.assertEqual(LabOrder.objects.count(), 0)
            self.assertEqual(LabCommandReceipt.objects.count(), 0)
        self.assertEqual(self.submit(key="record_security_event")["accession"], "LIS-A01-00000001")

    def test_sync_preserves_customized_order_and_catalogue_grants(self):
        doctor = Group.objects.get(name="Doctor")
        RolePermissionCustomization.objects.create(group=doctor, customized_by=self.manager)
        RolePermission.objects.filter(group=doctor, permission__code__in=[
            "laboratory.order_place", "laboratory.catalog_read",
        ]).delete()
        sync_rbac()
        self.assertFalse(RolePermission.objects.filter(group=doctor, permission__code="laboratory.order_place").exists())
        self.assertFalse(RolePermission.objects.filter(group=doctor, permission__code="laboratory.catalog_read").exists())
        self.assertTrue(RolePermission.objects.filter(group=doctor, permission__code="laboratory.clinical_read").exists())


@override_settings(**ORDER_SETTINGS)
class OrderConcurrencyTests(OrderFixtures, TransactionTestCase):
    def setUp(self):
        self.setup_lab()

    def send(self, key, gate=None):
        close_old_connections()
        try:
            client = client_for(self.doctor)
            if gate:
                gate.wait(timeout=10)
            response = scoped_post(client, ORDERS, self.payload(), department="CLINIC", key=key)
            return response.status_code, response.data
        finally:
            connections.close_all()

    def test_simultaneous_submissions_and_same_key(self):
        with ThreadPoolExecutor(max_workers=4) as pool:
            gate = Barrier(4)
            responses = list(pool.map(lambda key: self.send(key, gate), ["same", "other-a", "same", "other-b"]))
        self.assertEqual(sorted(code for code, _ in responses), [200, 201, 201, 201])
        self.assertEqual(responses[0][1]["id"], responses[2][1]["id"])
        self.assertEqual(list(LabOrder.objects.order_by("accession_sequence").values_list("accession_sequence", flat=True)),
                         [1, 2, 3])
        self.assertEqual(SecurityAuditEvent.objects.filter(action="laboratory.order.submitted").count(), 3)

    def compete_for_flag(self, action):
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
                self.assertTrue(arrived.wait(10), "Order never reached the module lock")
                action(flag)
            response = pending.result(timeout=10)
        self.assertFalse(LabOrder.objects.exists())
        self.assertFalse(NumberSeries.objects.filter(series_type="LIS_ACCESSION").exists())
        return response

    def test_retirement_that_wins_module_lock_rejects_stale_order(self):
        response = self.compete_for_flag(lambda flag: self.retire(self.test))
        self.assertEqual(response[0], 409, response[1])

    def test_module_disable_that_wins_lock_denies_order(self):
        def disable(flag):
            flag.is_enabled = False
            flag.save(update_fields=["is_enabled"])

        response = self.compete_for_flag(disable)
        self.assertEqual(response[0], 403, response[1])

    def test_role_revocation_that_wins_lock_denies_order(self):
        arrived = Event()
        original = order_access._share_lock

        def signal_at_assignment(model, pk):
            if model is RoleAssignment:
                arrived.set()
            original(model, pk)

        with ThreadPoolExecutor(max_workers=1) as pool, patch.object(order_access, "_share_lock", signal_at_assignment):
            with transaction.atomic():
                assignment = RoleAssignment.objects.select_for_update().get(user=self.doctor)
                pending = pool.submit(self.send, "race")
                self.assertTrue(arrived.wait(10), "Order never reached the role lock")
                assignment.revoked_at = timezone.now()
                assignment.revoked_by = self.manager
                assignment.save(update_fields=["revoked_at", "revoked_by"])
            response = pending.result(timeout=10)
        self.assertEqual(response[0], 403, response[1])
        self.assertFalse(LabOrder.objects.exists())
        self.assertFalse(NumberSeries.objects.filter(series_type="LIS_ACCESSION").exists())
