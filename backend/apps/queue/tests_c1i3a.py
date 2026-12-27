"""Queue scope and board authorization regressions."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.contrib import admin as django_admin
from django.test import RequestFactory
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility
from apps.identity.models import ModulePermission, RoleAssignment, RolePermission, StaffProfile
from apps.patients.models import PatientDepartmentAccessGrant as Grant, PatientDepartmentAccessRequest as AccessRequest
from apps.queue.models import DisplayBoard, WalkInTicket
from apps.patients.models import Patient
from apps.queue.tests import QueueTestBase, make_staff
from apps.scheduling.models import DoctorSchedule


class QueueAuthorizationTests(QueueTestBase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate() + timedelta(days=2)
        self.session(self.day, (11, 0), (13, 0))
        self.other = Department.objects.create(facility=self.facility, code="SURG", name="Surgery")
        self.other_doctor = self.make_doctor("DOC-2", "Other doctor", "NMC-2", self.facility, self.other)
        DoctorSchedule.objects.create(
            facility=self.facility, department=self.other, practitioner=self.other_doctor,
            weekday=(self.day.weekday() + 1) % 7, start_time="11:00", end_time="13:00",
            slot_minutes=15, valid_from=timezone.localdate(), session_type="walk_in",
        )
        self.foreign = Facility.objects.create(code="B02", name="Other facility", group_code="B02")
        self.foreign_dept = Department.objects.create(facility=self.foreign, code="MED", name="Other")
        self.foreign_doctor = self.make_doctor("DOC-3", "Foreign doctor", "NMC-3", self.foreign, self.foreign_dept)
        self.client = APIClient()
        self.desk = self.scoped_user("desk", "Front office")
        self.admin = self.scoped_user("admin", "Hospital administrator")
        self.base = "/api/v1/queue/walk-in/tickets/"
        self.boards = "/api/v1/queue/boards/"

    def scoped_user(self, name, role):
        user = get_user_model().objects.create_user(username=name)
        StaffProfile.objects.create(staff_code=name, full_name=name, user=user,
                                    facility=self.facility, department=self.opd)
        RoleAssignment.objects.create(user=user, group=Group.objects.get(name=role),
            facility=self.facility, department=self.opd, valid_from=timezone.localdate())
        return user

    def login(self, user, department="MED", facility="A01"):
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_FACILITY_CODE=facility, HTTP_X_DEPARTMENT_CODE=department)

    def issue(self, doctor=None, patient=None, **extra):
        return self.client.post(self.base, {
            "patient_id": str((patient or self.sita).pk),
            "practitioner_id": (doctor or self.doctor).pk, **extra,
        }, format="json")

    def grant(self, patient):
        now = timezone.now()
        req = AccessRequest.objects.create(
            patient=patient, facility=self.facility, department=self.opd, requester=self.desk,
            purpose="care_coordination", requested_expires_at=now + timedelta(days=1),
            expires_at=now + timedelta(hours=1),
        )
        return Grant.objects.create(request=req, patient=patient, facility=self.facility, department=self.opd,
            issued_by=self.admin, expires_at=now + timedelta(days=1), purpose="care_coordination")

    def test_department_issuance_requires_patient_grant_and_target_scope(self):
        self.login(self.desk)
        self.assertEqual(self.issue().status_code, 409)
        self.grant(self.sita)
        self.assertEqual(self.issue().status_code, 201)
        self.assertIn(self.issue(self.other_doctor).status_code, (403, 409))
        self.assertIn(self.issue(self.foreign_doctor).status_code, (403, 409))
        self.assertEqual(WalkInTicket.objects.count(), 1)

    def test_facility_wide_issuer_can_issue_without_department_grant(self):
        user = make_staff("wide", "Front office", self.facility)
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.assertEqual(self.issue(self.other_doctor).status_code, 201)

    def test_manipulated_context_and_foreign_patient_are_denied(self):
        self.login(self.desk, department="SURG")
        self.assertEqual(self.issue(self.other_doctor).status_code, 403)
        self.login(self.desk, facility="B02")
        self.assertEqual(self.issue(self.foreign_doctor).status_code, 403)
        self.login(self.desk, department="UNKNOWN")
        self.assertEqual(self.issue().status_code, 403)
        foreign_patient = self.make_patient("Foreign patient", self.foreign)
        self.login(self.desk)
        self.assertNotEqual(self.issue(patient=foreign_patient).status_code, 201)

    def test_restricted_merged_and_revoked_grants_are_not_usable(self):
        self.grant(self.sita)
        self.login(self.desk)
        self.sita.is_restricted = True
        self.sita.save(update_fields=["is_restricted"])
        self.assertNotEqual(self.issue().status_code, 201)
        merged = self.make_patient("Merged synthetic", self.facility)
        merged.status = Patient.Status.MERGED
        merged.merged_into = self.sita
        merged.save()
        self.assertNotEqual(self.issue(patient=merged).status_code, 201)
        self.sita.is_restricted = False
        self.sita.save(update_fields=["is_restricted"])
        grant = Grant.objects.get(patient=self.sita)
        self.assertIsNotNone(grant.closed_at)
        self.assertNotEqual(self.issue().status_code, 201)

    def test_admin_querysets_obey_department_scope(self):
        own = DisplayBoard.objects.create(facility=self.facility, department=self.opd, name="Own", code="own")
        DisplayBoard.objects.create(facility=self.facility, department=self.other, name="Other", code="other")
        request = RequestFactory().get("/admin/", HTTP_X_FACILITY_CODE="A01", HTTP_X_DEPARTMENT_CODE="MED")
        request.user = self.admin
        board_admin = django_admin.site._registry[DisplayBoard]
        self.assertEqual(list(board_admin.get_queryset(request).values_list("pk", flat=True)), [own.pk])
        request = RequestFactory().get("/admin/", HTTP_X_FACILITY_CODE="A01", HTTP_X_DEPARTMENT_CODE="SURG")
        request.user = self.admin
        self.assertFalse(board_admin.get_queryset(request).exists())

    def test_board_scope_applies_to_list_detail_create_update_and_rotation(self):
        own = DisplayBoard.objects.create(facility=self.facility, department=self.opd, name="Own", code="own")
        other = DisplayBoard.objects.create(facility=self.facility, department=self.other, name="Other", code="other")
        self.login(self.admin)
        self.assertEqual([r["id"] for r in self.client.get(self.boards).json()], [own.pk])
        self.assertEqual(self.client.get(f"{self.boards}{other.pk}/").status_code, 404)
        self.assertEqual(self.client.patch(f"{self.boards}{other.pk}/", {"is_active": False}, format="json").status_code, 404)
        self.assertEqual(self.client.post(f"{self.boards}{other.pk}/new-code/").status_code, 404)
        self.assertEqual(self.client.post(self.boards, {"name": "Bad", "department_code": "SURG"}, format="json").status_code, 400)
        self.assertEqual(self.client.patch(f"{self.boards}{own.pk}/", {"is_active": False}, format="json").status_code, 200)
        other.refresh_from_db()
        self.assertTrue(other.is_active)
        self.assertEqual(APIClient().get("/api/v1/queue/board/other/").status_code, 200)

    def test_inactive_staff_department_facility_and_unassigned_superuser_denied(self):
        self.login(self.desk)
        profile = self.desk.staff_profile
        profile.status = StaffProfile.Status.SUSPENDED
        profile.save()
        self.assertEqual(self.issue().status_code, 403)
        profile.status = StaffProfile.Status.ACTIVE
        profile.save()
        self.opd.is_active = False
        self.opd.save()
        self.assertEqual(self.issue().status_code, 403)
        self.opd.is_active = True
        self.opd.save()
        self.facility.is_active = False
        self.facility.save()
        self.assertEqual(self.issue().status_code, 403)
        self.facility.is_active = True
        self.facility.save()
        root = get_user_model().objects.create_superuser("root", password=None)
        self.login(root)
        self.assertEqual(self.issue().status_code, 403)

    def test_custom_role_grants_are_used_without_role_name_shortcuts(self):
        group = Group.objects.create(name="Custom queue desk")
        perm = ModulePermission.objects.get(code="queue.write")
        RolePermission.objects.create(group=group, permission=perm)
        user = get_user_model().objects.create_user(username="custom")
        StaffProfile.objects.create(staff_code="custom", full_name="Custom", user=user,
                                    facility=self.facility, department=self.opd)
        RoleAssignment.objects.create(user=user, group=group, facility=self.facility,
            department=self.opd, valid_from=timezone.localdate())
        self.grant(self.sita)
        self.login(user)
        self.assertEqual(self.issue().status_code, 201)
        self.assertNotEqual(self.issue(self.other_doctor).status_code, 201)
        self.assertEqual(self.client.get(self.boards).status_code, 403)

    def test_me_exposes_only_explicit_queue_grants(self):
        self.login(self.admin)
        result = self.client.get("/api/v1/auth/me/").json()
        self.assertIn("admin.write", result["queue_permissions"])
        self.assertNotIn("queue.write", result["queue_permissions"])
        root = get_user_model().objects.create_superuser("root2", password=None)
        self.login(root)
        self.assertEqual(self.client.get("/api/v1/auth/me/").json()["queue_permissions"], [])
