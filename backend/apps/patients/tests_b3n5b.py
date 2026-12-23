"""B3N5B registration, correction and portal scope regressions."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from threading import Event

from django.core.exceptions import ValidationError
from django.db import close_old_connections, transaction
from django.test import TestCase, TransactionTestCase, RequestFactory
from django.utils import timezone

from apps.core.models import Facility, SecurityAuditEvent, NumberSeries
from apps.identity.models import RoleAssignment, RolePermission, RolePermissionCustomization, ModulePermission
from apps.identity.rbac import sync_rbac
from apps.identity.tests_b3n2 import Fixture, PASSWORD
from apps.identity import lifecycle_services as facility_lifecycle
from apps.patients.models import Patient
from apps.patients.services import register_patient


def registration_data():
    return {"name": "Synthetic race patient", "sex": "F", "dob": date(1990, 1, 1)}


class CorrectionPolicyTests(Fixture, TestCase):
    def test_default_admin_corrections_and_registration(self):
        self.assertTrue(RolePermission.objects.filter(group__name="Hospital administrator",
            permission__code="registration.write").exists())
        self.client.force_authenticate(self.admin)
        response = self.client.post("/api/v1/patients/", {
            "name": "Synthetic registration", "sex": "F", "dob": "1990-01-01",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        patient_id = response.data["id"]
        body = {"changes": {"name": "Corrected synthetic"}, "reason": "Documented correction"}
        url = f"/api/v1/patients/{patient_id}/"
        preview = self.client.post(url + "correction-preview/", body, format="json")
        self.assertEqual(preview.status_code, 200, preview.data)
        self.assertEqual(self.client.patch(url, body | {"confirmation": preview.data["confirmation"],
            "password": "wrong"}, format="json").status_code, 403)
        self.assertEqual(self.client.patch(url, body | {"confirmation": preview.data["confirmation"],
            "password": PASSWORD}, format="json").status_code, 200)
        self.assertEqual(self.client.patch(url, body | {"confirmation": preview.data["confirmation"],
            "password": PASSWORD}, format="json").status_code, 409)

    def test_registration_write_does_not_grant_correction_or_recovery(self):
        front = self.staff("front", "Front office")
        patient = self.patient()
        self.client.force_authenticate(front)
        response = self.client.post(f"/api/v1/patients/{patient.pk}/correction-preview/",
            {"changes": {"name": "Forbidden"}, "reason": "Documented correction"}, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(RolePermission.objects.filter(group__name="Hospital administrator",
            permission__code__in=["registration.manage_consent", "portal.recover_account",
                                    "registration.reverse_patient_merge"]).exists())

    def test_customized_admin_grants_preserved(self):
        group = self.admin.role_assignments.first().group
        RolePermissionCustomization.objects.create(group=group, customized_by=self.root)
        RolePermission.objects.filter(group=group, permission__code="registration.write").delete()
        sync_rbac()
        self.assertFalse(RolePermission.objects.filter(group=group, permission__code="registration.write").exists())


class RegistrationLockTests(Fixture, TransactionTestCase):
    def test_stale_inactive_facility_rejected_without_number_or_patient(self):
        facility = Facility.objects.create(code="B33", name="Empty", group_code="B33")
        Facility.objects.filter(pk=facility.pk).update(is_active=False)
        before = NumberSeries.objects.count()
        with self.assertRaises(ValidationError):
            register_patient(facility=facility, data=registration_data(), registered_by=None)
        self.assertFalse(Patient.objects.filter(registered_facility=facility).exists())
        self.assertEqual(NumberSeries.objects.count(), before)

    def test_deactivation_wins_registration_waits_and_rechecks(self):
        facility = Facility.objects.create(code="B33", name="Empty", group_code="B33")
        request = RequestFactory().get("/", HTTP_X_FACILITY_CODE="B33")
        request.user = self.root
        preview = facility_lifecycle.preview(request, "facility", facility.pk, "deactivate")
        started = Event()
        def register():
            close_old_connections()
            try:
                started.set()
                try:
                    register_patient(facility=facility, data=registration_data(), registered_by=None)
                    return "created"
                except ValidationError:
                    return "denied"
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                Facility.objects.select_for_update().get(pk=facility.pk)
                future = pool.submit(register)
                self.assertTrue(started.wait(5))
                facility_lifecycle.apply(request, "facility", facility.pk, "deactivate",
                    confirmation=preview["confirmation"], reason="operational_change",
                    confirmed=True, password=PASSWORD)
            self.assertEqual(future.result(timeout=10), "denied")
        self.assertFalse(Patient.objects.filter(registered_facility=facility).exists())
        self.assertFalse(SecurityAuditEvent.objects.filter(action="patient.registered", facility=facility).exists())

    def test_registration_wins_before_deactivation(self):
        facility = Facility.objects.create(code="B33", name="Empty", group_code="B33")
        request = RequestFactory().get("/", HTTP_X_FACILITY_CODE="B33")
        request.user = self.root
        preview = facility_lifecycle.preview(request, "facility", facility.pk, "deactivate")
        started = Event()
        def deactivate():
            close_old_connections()
            try:
                started.set()
                facility_lifecycle.apply(request, "facility", facility.pk, "deactivate",
                    confirmation=preview["confirmation"], reason="operational_change",
                    confirmed=True, password=PASSWORD)
            finally:
                close_old_connections()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                patient = register_patient(facility=facility, data=registration_data(), registered_by=None)
                future = pool.submit(deactivate)
                self.assertTrue(started.wait(5))
            future.result(timeout=10)
        facility.refresh_from_db()
        self.assertFalse(facility.is_active)
        self.assertTrue(Patient.objects.filter(pk=patient.pk, registered_facility=facility).exists())


class PortalScopeTests(Fixture, TestCase):
    def setUp(self):
        super().setUp()
        from django.contrib.auth import get_user_model
        from apps.portal.models import PatientAccount
        from apps.core.modules import set_module_enabled
        set_module_enabled(self.facility, "portal", True)
        self.p = self.patient()
        user = get_user_model().objects.create_user(username="synthetic-portal")
        self.account = PatientAccount.objects.create(user=user, patient=self.p, phone="9800000001",
                                                     consent_at=timezone.now())
        self.client.force_authenticate(self.admin)
        self.url = f"/api/v1/portal/patients/{self.p.pk}/account-status/"
        self.action = f"/api/v1/portal/accounts/{self.account.pk}/lifecycle/suspend/"

    def test_facility_grant_with_selected_department_and_header_validation(self):
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="MED")
        self.assertEqual(self.client.get(self.url).status_code, 200)
        preview = self.client.get(self.action)
        self.assertEqual(preview.status_code, 200, preview.data)
        response = self.client.post(self.action, {"confirmation": preview.data["confirmation"],
            "reason": "patient_request", "confirmed": True, "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="UNKNOWN")
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE="B31", HTTP_X_DEPARTMENT_CODE="MED")
        self.assertEqual(self.client.get(self.url + "?department=SURG").status_code, 403)
        self.assertEqual(self.client.get(self.url + "?facility=B32").status_code, 403)

    def test_department_only_cannot_remove_headers_to_gain_authority(self):
        self.client.force_authenticate(self.dept_admin)
        for headers in ({"HTTP_X_FACILITY_CODE": "B31"},
                        {"HTTP_X_FACILITY_CODE": "B31", "HTTP_X_DEPARTMENT_CODE": "MED"}):
            self.client.credentials(**headers)
            self.assertEqual(self.client.get(self.url).status_code, 403)
            self.assertEqual(self.client.get(self.action).status_code, 403)

    def test_confirmation_rechecks_current_authorization(self):
        preview = self.client.get(self.action).data
        assignment = RoleAssignment.objects.get(user=self.admin)
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        response = self.client.post(self.action, {"confirmation": preview["confirmation"],
            "reason": "patient_request", "confirmed": True, "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 403)
        self.account.refresh_from_db()
        self.assertTrue(self.account.is_active)

    def test_confirmation_cannot_be_reused_for_another_account(self):
        from django.contrib.auth import get_user_model
        from apps.portal.models import PatientAccount
        from apps.patients.services import register_patient
        other = register_patient(facility=self.facility, registered_by=None,
            data={"name": "Other synthetic patient", "sex": "F", "dob": date(1991, 1, 1)})
        user = get_user_model().objects.create_user(username="other-synthetic-portal")
        account = PatientAccount.objects.create(user=user, patient=other, phone="9800000002", consent_at=timezone.now())
        preview = self.client.get(self.action).data
        response = self.client.post(f"/api/v1/portal/accounts/{account.pk}/lifecycle/suspend/", {
            "confirmation": preview["confirmation"], "reason": "patient_request",
            "confirmed": True, "password": PASSWORD}, format="json")
        self.assertEqual(response.status_code, 409)
        account.refresh_from_db()
        self.assertTrue(account.is_active)
