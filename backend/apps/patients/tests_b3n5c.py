"""Explicit department grants, authorization, history and PostgreSQL races."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from uuid import uuid4

from django.contrib.auth import get_user_model
from django.db import close_old_connections
from django.test import TestCase, TransactionTestCase, RequestFactory
from django.utils import timezone
from rest_framework.exceptions import APIException

from apps.core.models import Department, SecurityAuditEvent
from apps.identity.tests_b3n2 import Fixture, PASSWORD
from apps.identity.models import RoleAssignment
from . import access_services as service
from .models import (Patient, PatientDepartmentAccessGrant as Grant,
                     PatientDepartmentAccessRequest as AccessRequest)
from .selectors import authorized_patients


class AccessFixture(Fixture):
    def setUp(self):
        super().setUp()
        self.approver = self.staff("approver", "Hospital administrator")
        self.p = self.patient()
        self.expiry = timezone.now() + timedelta(days=5)

    def req(self, user, department=None):
        headers = {"HTTP_X_FACILITY_CODE": self.facility.code}
        if department:
            headers["HTTP_X_DEPARTMENT_CODE"] = department.code
        request = RequestFactory().post("/", **headers)
        request.user = get_user_model().objects.get(pk=user.pk)
        return request

    def create(self, user=None, department=None):
        user, department = user or self.admin, department or self.dept
        request = self.req(user, department)
        p = service.preview_request(request, self.p.pk, department.pk, "care_coordination", self.expiry)
        return service.create_request(request, self.p.pk, department.pk, "care_coordination", self.expiry,
                                      p["confirmation"], PASSWORD, True)

    def approve(self, row, user=None):
        request = self.req(user or self.approver)
        p = service.preview_decision(request, row.pk, "approve", "appropriate_access")
        service.decide(request, row.pk, "approve", "appropriate_access", p["confirmation"], PASSWORD, True)
        return Grant.objects.get(request=row)


class DepartmentAccessTests(AccessFixture, TestCase):
    def test_request_approval_visibility_and_revocation(self):
        row = self.create()
        self.assertFalse(authorized_patients(self.req(self.doctor, self.dept), self.facility).filter(pk=self.p.pk).exists())
        grant = self.approve(row)
        self.assertTrue(authorized_patients(self.req(self.doctor, self.dept), self.facility).filter(pk=self.p.pk).exists())
        self.assertFalse(authorized_patients(self.req(self.doctor, self.other_dept), self.facility).filter(pk=self.p.pk).exists())
        self.client.force_authenticate(self.doctor)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="MED")
        self.assertEqual(self.client.get(f"/api/v1/patients/{self.p.pk}/").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/patients/", {"uhid": self.p.uhid}).data["count"], 1)
        request = self.req(self.admin)
        preview = service.preview_revoke(request, grant.pk, "care_complete")
        service.revoke(request, grant.pk, "care_complete", preview["confirmation"], PASSWORD, True)
        self.assertFalse(authorized_patients(self.req(self.doctor, self.dept), self.facility).filter(pk=self.p.pk).exists())
        grant.refresh_from_db()
        self.assertEqual(grant.closure, Grant.Closure.REVOKED)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="patient.department_access.revoked").exists())

    def test_independence_and_real_staff_department(self):
        row = self.create()
        with self.assertRaises(APIException):
            service.preview_decision(self.req(self.admin), row.pk, "approve", "appropriate_access")
        with self.assertRaises(APIException):
            service.preview_decision(self.req(self.dept_admin, self.other_dept), row.pk, "approve", "appropriate_access")
        with self.assertRaises(APIException):
            service.preview_decision(self.req(self.doctor), row.pk, "approve", "appropriate_access")
        # Facility-wide approver with no staff department may select the target in UI.
        service.preview_decision(self.req(self.approver, self.dept), row.pk, "approve", "appropriate_access")

    def test_no_blind_requests_or_cross_facility(self):
        for patient in (self.p.pk, uuid4()):
            with self.assertRaises(APIException):
                service.preview_request(self.req(self.doctor, self.dept), patient, self.dept.pk,
                                        "care_coordination", self.expiry)
        other = Department.objects.create(facility=self.other, code="OTHER", name="Other")
        with self.assertRaises(APIException):
            service.preview_request(self.req(self.admin), self.p.pk, other.pk, "care_coordination", self.expiry)
        self.approve(self.create())
        with self.assertRaises(APIException):
            service.preview_request(self.req(self.doctor, self.other_dept), self.p.pk, self.other_dept.pk,
                                    "care_coordination", self.expiry)

    def test_confirmation_password_expiry_and_permission_recheck(self):
        row = self.create()
        req = self.req(self.approver)
        preview = service.preview_decision(req, row.pk, "approve", "appropriate_access")
        with self.assertRaises(APIException):
            service.decide(req, row.pk, "approve", "appropriate_access", preview["confirmation"], "wrong", True)
        role = RoleAssignment.objects.get(user=self.approver)
        role.revoked_at = timezone.now()
        role.save(update_fields=["revoked_at"])
        with self.assertRaises(APIException):
            service.decide(req, row.pk, "approve", "appropriate_access", preview["confirmation"], PASSWORD, True)
        self.assertFalse(Grant.objects.filter(request=row).exists())

    def test_expired_confirmation_and_changed_patient(self):
        row = self.create()
        req = self.req(self.approver)
        preview = service.preview_decision(req, row.pk, "approve", "appropriate_access")
        self.p.name = "Synthetic changed"
        self.p.save()
        with self.assertRaises(APIException):
            service.decide(req, row.pk, "approve", "appropriate_access", preview["confirmation"], PASSWORD, True)

    def test_expired_requests_and_grants(self):
        row = self.create()
        from unittest.mock import patch
        with patch("apps.patients.access_services.timezone.now", return_value=timezone.now() + timedelta(days=6)):
            with self.assertRaises(APIException):
                service.preview_decision(self.req(self.approver), row.pk, "approve", "appropriate_access")
        grant = self.approve(row)
        with patch("apps.patients.selectors.timezone.now", return_value=self.expiry + timedelta(seconds=1)):
            self.assertFalse(authorized_patients(self.req(self.doctor, self.dept), self.facility).filter(pk=self.p.pk).exists())
        self.assertIsNone(grant.closed_at)

    def test_restriction_and_merge_invalidate_without_restoration(self):
        grant = self.approve(self.create())
        self.p.is_restricted = True
        self.p.save(update_fields=["is_restricted"])
        grant.refresh_from_db()
        self.assertEqual(grant.closure, Grant.Closure.INVALIDATED)
        self.p.is_restricted = False
        self.p.save(update_fields=["is_restricted"])
        self.assertFalse(authorized_patients(self.req(self.doctor, self.dept), self.facility).filter(pk=self.p.pk).exists())

    def test_department_request_requires_existing_grant_and_matching_department(self):
        self.approve(self.create())
        with self.assertRaises(APIException):
            service.preview_request(self.req(self.dept_admin, self.other_dept), self.p.pk, self.other_dept.pk,
                                    "care_coordination", self.expiry)

    def test_scope_and_operation_permissions_are_separate(self):
        self.approve(self.create())
        self.assertFalse(authorized_patients(self.req(self.doctor, self.dept), self.facility,
                                              ("registration.correct_patient_contact",)).exists())

    def test_history_is_immutable_and_no_admin_registration(self):
        grant = self.approve(self.create())
        from apps.core.errors import AppendOnlyError
        with self.assertRaises(AppendOnlyError):
            Grant.objects.filter(pk=grant.pk).update(purpose="other")
        grant.purpose = "other"
        with self.assertRaises(AppendOnlyError):
            grant.save()
        from django.contrib import admin
        self.assertNotIn(Grant, admin.site._registry)
        self.assertNotIn(AccessRequest, admin.site._registry)

    def test_api_private_and_unauthorized(self):
        self.client.force_authenticate(self.doctor)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="MED")
        r = self.client.get("/api/v1/patient-access/grants/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.data["results"], [])
        self.assertEqual(r["Cache-Control"], "no-store")
        r = self.client.post("/api/v1/patient-access/requests/preview/", {
            "patient": str(self.p.pk), "department": self.dept.pk, "purpose": "care_coordination",
            "expires_at": self.expiry.isoformat()}, format="json")
        self.assertEqual(r.status_code, 403)

    def test_renewal_creates_new_history_and_requires_independent_approval(self):
        old = self.approve(self.create())
        self.expiry += timedelta(days=5)
        renewal = self.create(user=self.dept_admin)
        new = self.approve(renewal)
        old.refresh_from_db()
        self.assertEqual(old.closure, Grant.Closure.SUPERSEDED)
        self.assertNotEqual(old.pk, new.pk)
        self.assertGreater(new.expires_at, old.expires_at)
        self.assertTrue(authorized_patients(self.req(self.doctor, self.dept), self.facility).filter(pk=self.p.pk).exists())

    def test_department_deactivation_invalidates_and_restore_does_not_reopen(self):
        grant = self.approve(self.create(department=self.other_dept))
        self.client.force_authenticate(self.admin)
        self.assertEqual(self.perform("department", self.other_dept.pk, "deactivate").status_code, 200)
        grant.refresh_from_db()
        self.assertEqual(grant.closure, Grant.Closure.INVALIDATED)
        self.assertEqual(self.perform("department", self.other_dept.pk, "restore").status_code, 200)
        from .selectors import patients_in_department, visible_patient_queryset
        self.assertFalse(patients_in_department(visible_patient_queryset(self.facility), facility=self.facility,
                                                 department=self.other_dept).exists())

    def test_merge_state_invalidates_pending_and_grants(self):
        grant = self.approve(self.create())
        self.expiry += timedelta(days=4)
        pending = self.create()
        from datetime import date
        from .services import register_patient
        target = register_patient(facility=self.facility, registered_by=None,
            data={"name": "Synthetic distinct target", "sex": "M", "dob": date(1985, 1, 1)})
        self.p.status, self.p.merged_into = Patient.Status.MERGED, target
        self.p.save()
        grant.refresh_from_db()
        pending.refresh_from_db()
        self.assertEqual(grant.closure, Grant.Closure.INVALIDATED)
        self.assertEqual(pending.status, AccessRequest.Status.EXPIRED)

    def test_superuser_without_explicit_grant_cannot_approve(self):
        row = self.create()
        with self.assertRaises(APIException):
            service.preview_decision(self.req(self.root), row.pk, "approve", "appropriate_access")

    def test_reject_is_recorded_and_reason_must_match_action(self):
        row = self.create()
        request = self.req(self.approver)
        with self.assertRaises(APIException):
            service.preview_decision(request, row.pk, "approve", "insufficient_basis")
        preview = service.preview_decision(request, row.pk, "reject", "insufficient_basis")
        service.decide(request, row.pk, "reject", "insufficient_basis", preview["confirmation"], PASSWORD, True)
        row.refresh_from_db()
        self.assertEqual(row.status, AccessRequest.Status.REJECTED)
        self.assertFalse(Grant.objects.filter(request=row).exists())


class DepartmentAccessConcurrencyTests(AccessFixture, TransactionTestCase):
    def test_parallel_approval_is_single_use(self):
        row = self.create()
        request = self.req(self.approver)
        preview = service.preview_decision(request, row.pk, "approve", "appropriate_access")
        barrier = Barrier(2)
        def run():
            close_old_connections()
            try:
                req = self.req(self.approver)
                barrier.wait(timeout=10)
                service.decide(req, row.pk, "approve", "appropriate_access", preview["confirmation"], PASSWORD, True)
                return "ok"
            except APIException:
                return "denied"
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(lambda _: run(), range(2))), ["ok", "denied"])
        self.assertEqual(Grant.objects.filter(request=row).count(), 1)

    def test_renewal_and_revocation_cannot_both_use_stale_previews(self):
        grant = self.approve(self.create())
        self.expiry += timedelta(days=5)
        row = self.create()
        approval = service.preview_decision(self.req(self.approver), row.pk, "approve", "appropriate_access")
        revocation = service.preview_revoke(self.req(self.admin), grant.pk, "security_concern")
        barrier = Barrier(2)
        def run(action):
            close_old_connections()
            try:
                barrier.wait(timeout=10)
                if action == "approve":
                    service.decide(self.req(self.approver), row.pk, "approve", "appropriate_access",
                                   approval["confirmation"], PASSWORD, True)
                else:
                    service.revoke(self.req(self.admin), grant.pk, "security_concern",
                                   revocation["confirmation"], PASSWORD, True)
                return "ok"
            except APIException:
                return "denied"
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(run, ("approve", "revoke"))), ["ok", "denied"])
        self.assertLessEqual(Grant.objects.filter(patient=self.p, department=self.dept, closed_at__isnull=True).count(), 1)
