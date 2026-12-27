from datetime import timedelta

from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.models import Department, Facility, SecurityAuditEvent
from .models import RoleAssignment, RolePermissionChange, StaffProfile, User
from .rbac import sync_rbac

HISTORY = "/api/v1/rbac/workspace/history/"
EVENTS = "/api/v1/rbac/workspace/security-events/"


class AuditWorkspaceTests(APITestCase):
    def setUp(self):
        self.facility = Facility.objects.create(code="T91", name="Test", group_code="A01")
        self.other = Facility.objects.create(code="T92", name="Other", group_code="A01")
        self.department = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        sync_rbac()
        self.root = User.objects.create_superuser(username="audit-root", password="test-password")
        self.admin = self.staff("audit-admin")
        self.dept = self.staff("audit-dept", self.department)
        self.client.credentials(HTTP_X_FACILITY_CODE="T91")
        self.client.force_authenticate(self.admin)

    def staff(self, name, department=None):
        user = User.objects.create_user(username=name)
        StaffProfile.objects.create(staff_code=name, user=user, full_name=name,
                                    facility=self.facility, department=department)
        RoleAssignment.objects.create(user=user, group=Group.objects.get(name="Hospital administrator"),
                                      facility=self.facility, department=department, valid_from=timezone.localdate())
        return user

    def event(self, facility=None):
        return SecurityAuditEvent.objects.create(facility=facility or self.facility, actor=self.admin,
            action="rbac.assignment.created", result="success", resource_type="assignment",
            resource_id="private-reference", remote_addr="127.0.0.1",
            metadata={"role": "Doctor", "secret": "private-value"})

    def test_scope_and_redaction(self):
        self.event()
        self.event(self.other)
        SecurityAuditEvent.objects.create(facility=self.facility, action="patient.updated",
            result="success", resource_type="patients.patient", resource_id="private-patient-id")
        response = self.client.get(EVENTS)
        self.assertEqual(response.status_code, 200)
        row = next(row for row in response.data["results"] if row["action"] == "rbac.assignment.created")
        self.assertEqual(row["metadata"], {"role": "Doctor"})
        self.assertNotIn("resource_id", row)
        self.assertNotIn("remote_addr", row)
        self.assertEqual(len(response.data["results"]), 2)
        self.assertNotIn("private-patient-id", str(self.client.get("/api/v1/security-events/").data))
        self.assertEqual(self.client.get(HISTORY).status_code, 403)
        self.client.force_authenticate(self.dept)
        self.assertEqual(self.client.get(EVENTS, HTTP_X_DEPARTMENT_CODE="MED").status_code, 403)
        self.client.force_authenticate(self.admin)
        self.client.credentials(HTTP_X_FACILITY_CODE="T92")
        self.assertEqual(self.client.get(EVENTS).status_code, 403)

    def test_cursor_stable_with_new_insert_and_bound_to_filters(self):
        for _ in range(30):
            self.event()
        first = self.client.get(EVENTS).data
        self.assertEqual(len(first["results"]), 25)
        self.event()
        second = self.client.get(EVENTS, {"cursor": first["next"]}).data
        self.assertEqual(len(second["results"]), 5)
        self.assertFalse({r["id"] for r in first["results"]} & {r["id"] for r in second["results"]})
        previous = self.client.get(EVENTS, {"cursor": second["previous"]}).data
        self.assertEqual(previous["results"], first["results"])
        self.assertEqual(self.client.get(EVENTS, {"cursor": first["next"], "result": "failure"}).status_code, 400)
        self.assertEqual(self.client.get(EVENTS, {"page_size": "101"}).status_code, 400)
        self.assertEqual(self.client.get(EVENTS, {"sort": "metadata"}).status_code, 400)
        self.assertEqual(self.client.get(EVENTS, {"date_from": "2020-01-01", "date_to": "2025-01-01"}).status_code, 400)

    def test_global_history_filters(self):
        RolePermissionChange.objects.create(group=Group.objects.get(name="Doctor"), changed_by=self.root,
            permissions_before=["patients.read"], permissions_after=["appointments.read"])
        self.client.force_authenticate(self.root)
        response = self.client.get(HISTORY, {"module": "appointments", "change_type": "added"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["results"][0]["added"], ["appointments.read"])
        response = self.client.get(HISTORY, {"permission": "patients.read", "change_type": "removed"})
        self.assertEqual(len(response.data["results"]), 1)
        response = self.client.get(HISTORY, {"change_type": "both"})
        self.assertEqual(len(response.data["results"]), 1)
        self.assertEqual(self.client.post(HISTORY, {}, format="json").status_code, 405)

    def test_oldest_cursor_excludes_later_insertions(self):
        for _ in range(30):
            self.event()
        first = self.client.get(EVENTS, {"sort": "oldest"}).data
        self.event()
        second = self.client.get(EVENTS, {"sort": "oldest", "cursor": first["next"]}).data
        self.assertEqual(len(second["results"]), 5)
        self.assertIsNone(second["next"])
        self.assertEqual(self.client.get(EVENTS, {"date_to": "0001-01-01"}).status_code, 400)
