"""Clinical access must follow the assigned treatment relationship and patient scope."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.errors import ModuleLockedError
from apps.core.models import Department
from apps.core.modules import set_module_enabled, is_module_enabled
from apps.identity.models import RoleAssignment, StaffProfile, PractitionerProfile
from apps.patients.models import Patient, PatientDepartmentAccessRequest, PatientDepartmentAccessGrant
from apps.emr import services
from apps.emr.selectors import encounter_for_walk_in_ticket
from apps.emr.tests import WalkInEncounterBase


class ClinicalAuthorizationTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.ticket = self.issue(self.sita)
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        self.url = f"/api/v1/emr/encounters/{self.encounter.pk}/"

    def test_unrelated_doctor_cannot_read_write_or_search_history(self):
        other = self.make_doctor("DOC-OTHER", "Other doctor", "NMC-OTHER", self.facility, self.opd)
        self.client.force_authenticate(other.staff.user)
        for suffix in ("", "note/", "vitals/", "diagnoses/", "prescriptions/"):
            self.assertEqual(self.client.get(self.url + suffix).status_code, 404)
        self.assertEqual(self.client.post(self.url + "note/addenda/", {"text": "x"}, format="json").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/emr/encounters/?patient={self.sita.pk}").data, [])
        self.assertEqual(self.client.get(f"/api/v1/emr/encounters/history/?patient={self.sita.pk}").data, [])

    def test_department_role_without_patient_grant_is_denied(self):
        user = get_user_model().objects.create_user(username="department-doctor")
        staff = StaffProfile.objects.create(user=user, facility=self.facility, department=self.opd,
                                            staff_code="DEPT-DOC", full_name="Department doctor")
        doctor = PractitionerProfile.objects.create(staff=staff, registration_no="DEPT-REG")
        RoleAssignment.objects.create(user=user, group=Group.objects.get(name="Doctor"), facility=self.facility,
                                      department=self.opd, valid_from=timezone.localdate())
        from apps.emr.models import Encounter
        Encounter.objects.filter(pk=self.encounter.pk).update(practitioner=doctor)
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        from datetime import timedelta
        approver = get_user_model().objects.create_user(username="independent-approver")
        now = timezone.now()
        expires = now + timedelta(days=1)
        purpose = PatientDepartmentAccessRequest.Purpose.CONTINUING_CARE
        request = PatientDepartmentAccessRequest.objects.create(
            patient=self.sita, facility=self.facility, department=self.opd, requester=user,
            purpose=purpose, requested_expires_at=expires, expires_at=expires,
            status=PatientDepartmentAccessRequest.Status.APPROVED, decided_by=approver, decided_at=now,
        )
        grant = PatientDepartmentAccessGrant.objects.create(
            patient=self.sita, facility=self.facility, department=self.opd, request=request,
            issued_by=approver, issued_at=now, expires_at=expires, purpose=purpose,
        )
        self.assertEqual(self.client.get(self.url).status_code, 200)
        grant.closed_at = now
        grant.closed_by = approver
        grant.closure = PatientDepartmentAccessGrant.Closure.REVOKED
        grant.save()
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_restricted_and_merged_patients_remain_hidden(self):
        self.client.force_authenticate(self.doctor.staff.user)
        Patient.objects.filter(pk=self.sita.pk).update(is_restricted=True)
        self.assertEqual(self.client.get(self.url).status_code, 404)
        Patient.objects.filter(pk=self.sita.pk).update(is_restricted=False, status=Patient.Status.MERGED, merged_into=self.ram)
        self.assertEqual(self.client.get(self.url).status_code, 404)

    def test_active_encounter_blocks_module_disable(self):
        with self.assertRaisesRegex(ModuleLockedError, "1 encounters"):
            set_module_enabled(self.facility, "emr", False)
        self.assertTrue(is_module_enabled(self.facility, "emr"))
        from apps.queue import services as queue
        queue.cancel(self.ticket.pk, "Patient left")
        set_module_enabled(self.facility, "emr", False)
        self.assertFalse(is_module_enabled(self.facility, "emr"))

    def test_admin_queryset_cannot_bypass_treatment_scope(self):
        from django.contrib import admin
        from django.test import RequestFactory
        from apps.emr.models import Encounter
        other = self.make_doctor("DOC-ADMIN-OTHER", "Other doctor", "NMC-ADMIN-OTHER", self.facility, self.opd)
        request = RequestFactory().get("/admin/", HTTP_X_FACILITY_CODE=self.facility.code)
        model_admin = admin.site._registry[Encounter]
        request.user = other.staff.user
        self.assertFalse(model_admin.get_queryset(request).filter(pk=self.encounter.pk).exists())
        request.user = self.doctor.staff.user
        self.assertTrue(model_admin.get_queryset(request).filter(pk=self.encounter.pk).exists())
