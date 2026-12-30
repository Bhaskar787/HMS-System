"""Operational scope comes from assignments, never the staff home or superuser flag."""
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility
from apps.core.modules import set_module_enabled
from .access import granted_permission_codes, user_has_scoped_permission
from .models import RoleAssignment, RolePermission, RolePermissionCustomization, StaffProfile
from .rbac import sync_rbac


class OperationalScopeTests(TestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="S01", name="Synthetic", group_code="S01")
        self.other = Facility.objects.create(code="S02", name="Other", group_code="S02")
        self.a = Department.objects.create(facility=self.facility, code="A", name="A")
        self.b = Department.objects.create(facility=self.facility, code="B", name="B")
        self.client = APIClient()

    def actor(self, name, role, department=None, home=None, superuser=False):
        user = get_user_model().objects.create_user(username=name, is_superuser=superuser, is_staff=superuser)
        StaffProfile.objects.create(user=user, staff_code=name, full_name=name, facility=self.facility, department=home)
        self.assign(user, role, department)
        return user

    def assign(self, user, role, department=None):
        return RoleAssignment.objects.create(user=user, group=Group.objects.get(name=role),
            facility=self.facility, department=department, valid_from=timezone.localdate())

    def codes(self, user, department=None):
        return granted_permission_codes(user, facility=self.facility, department=department, explicit_only=True)

    def test_superuser_with_operational_assignment_and_no_implicit_clinical_access(self):
        user = self.actor("system", "Hospital administrator", superuser=True)
        self.assertIn("queue.read", self.codes(user))
        self.assertNotIn("queue.write", self.codes(user))
        self.assertIn("appointments.manage_schedule_lifecycle", self.codes(user))
        self.assertNotIn("emr.write", self.codes(user))
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_FACILITY_CODE="S02")
        self.assertEqual(self.client.get("/api/v1/queue/walk-in/discovery/").status_code, 403)

    def test_me_laboratory_navigation_permissions_are_explicit_and_department_scoped(self):
        user = self.actor("lab-navigation", "Hospital administrator", superuser=True)
        self.assign(user, "Lab technologist", self.b)
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_FACILITY_CODE="S01", HTTP_X_DEPARTMENT_CODE="A")
        different = self.client.get("/api/v1/auth/me/")
        self.assertEqual(different.status_code, 200)
        self.assertEqual((different.data["facility"], different.data["facility_name"]), ("S01", "Synthetic"))
        self.assertIn("laboratory.catalog_configure", different.data["facility_permissions"])
        self.assertNotIn("laboratory.result_enter", different.data["permissions"])
        self.assertNotIn("laboratory.report_issue", different.data["permissions"])
        self.client.credentials(HTTP_X_FACILITY_CODE="S01", HTTP_X_DEPARTMENT_CODE="B")
        assigned = self.client.get("/api/v1/auth/me/")
        self.assertEqual(assigned.status_code, 200)
        self.assertIn("laboratory.result_enter", assigned.data["permissions"])
        self.assertNotIn("laboratory.result_enter", assigned.data["facility_permissions"])

    def test_scoped_permission_does_not_borrow_unrelated_wide_scope(self):
        user = self.actor("mixed", "Front office", self.b, home=self.a)
        self.assign(user, "Lab technologist")
        self.assertNotIn("queue.write", self.codes(user))
        self.assertIn("queue.write", self.codes(user, self.b))
        self.assertNotIn("queue.write", self.codes(user, self.a))
        self.client.force_authenticate(user)
        self.client.credentials(HTTP_X_FACILITY_CODE="S01", HTTP_X_DEPARTMENT_CODE="A")
        self.assertEqual(self.client.get("/api/v1/queue/walk-in/discovery/").status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE="S01", HTTP_X_DEPARTMENT_CODE="B")
        self.assertEqual(self.client.get("/api/v1/queue/walk-in/discovery/").status_code, 200)
        self.b.is_active = False
        self.b.save()
        self.assertEqual(self.client.get("/api/v1/queue/walk-in/discovery/").status_code, 403)

    def test_central_reception_and_multiple_department_assignments(self):
        wide = self.actor("central", "Front office", home=self.a)
        narrow = self.actor("desk", "Front office", self.b, home=self.a)
        self.assign(narrow, "Nurse", self.a)
        self.assertIn("queue.write", self.codes(wide, self.b))
        self.assertIn("queue.write", self.codes(narrow, self.b))
        self.assertNotIn("queue.write", self.codes(narrow, self.a))
        self.assertNotIn("queue.write", self.codes(narrow))

    def test_customized_grants_survive_sync_and_modules_still_apply(self):
        user = self.actor("custom", "Front office")
        group = Group.objects.get(name="Front office")
        RolePermission.objects.filter(group=group, permission__code__in=["queue.read", "queue.write"]).delete()
        RolePermissionCustomization.objects.create(group=group, customized_by=user)
        sync_rbac()
        self.assertNotIn("queue.read", self.codes(user))
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get("/api/v1/queue/walk-in/discovery/").status_code, 403)
        set_module_enabled(self.facility, "queue", False)
        self.assertFalse(user_has_scoped_permission(user, "queue.read", facility=self.facility))
