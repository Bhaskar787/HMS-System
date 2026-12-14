from datetime import date
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.management import call_command
from django.test import TestCase
from rest_framework.test import APITestCase

from apps.core.catalog import MODULES
from apps.core.models import Department, Facility, FacilityModule, SecurityAuditEvent
from apps.core.modules import is_module_enabled, set_module_enabled
from apps.identity.access import effective_permission_codes, user_has_permission
from apps.identity.models import (
    RoleAssignment,
    RolePermission,
    RolePermissionChange,
    RolePermissionCustomization,
    User,
)
from apps.identity.rbac import sync_rbac
from apps.identity.rbac_catalog import ROLE_MATRIX, permissions_for_role


class RbacSeedTests(TestCase):
    def test_seed_creates_roles_modules_and_matrix(self):
        with patch.dict("os.environ", {"HMS_DEMO_PASSWORD": "LocalDemo!2026"}):
            call_command("seed_initial")
            call_command("seed_initial")
        self.assertEqual(Group.objects.filter(name="Doctor").count(), 1)
        self.assertEqual(FacilityModule.objects.filter(facility__code="A01").count(), len(MODULES))
        self.assertTrue(
            RolePermission.objects.filter(group__name="Doctor", permission__code="emr.write").exists()
        )
        self.assertFalse(
            RolePermission.objects.filter(group__name="IT administrator", permission__code="emr.read").exists()
        )
        self.assertTrue(
            RolePermission.objects.filter(
                group__name="IT administrator", permission__code="admin.write"
            ).exists()
        )
        self.assertTrue(
            RolePermission.objects.filter(
                group__name="IT administrator", permission__code="admin.read"
            ).exists()
        )
        self.assertTrue(User.objects.filter(username="itadmin").exists())

    def test_p1_on_later_phases_off_admin_always_on(self):
        call_command("seed_initial")
        facility = Facility.objects.get(code="A01")
        self.assertTrue(is_module_enabled(facility, "registration"))
        self.assertTrue(is_module_enabled(facility, "admin"))
        self.assertFalse(is_module_enabled(facility, "emergency"))
        self.assertFalse(is_module_enabled(facility, "portal"))
        self.assertFalse(is_module_enabled(facility, "radiology"))


class PermissionMatrixTests(TestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="B02", name="Branch", group_code="A01")
        sync_rbac()

    def assign(self, role, username="u"):
        user = User.objects.create_user(username=username, password="x")
        group = Group.objects.get(name=role)
        from apps.identity.models import StaffProfile

        StaffProfile.objects.create(
            staff_code=f"S-{username}", full_name=username, user=user, facility=self.facility
        )
        RoleAssignment.objects.create(
            user=user, group=group, facility=self.facility, valid_from=date(2026, 1, 1)
        )
        return user

    def test_doctor_has_emr_not_billing(self):
        user = self.assign("Doctor")
        self.assertTrue(user_has_permission(user, "emr.write", facility=self.facility))
        self.assertTrue(user_has_permission(user, "emr.read", facility=self.facility))
        self.assertFalse(user_has_permission(user, "billing.write", facility=self.facility))

    def test_it_admin_has_no_clinical_access(self):
        user = self.assign("IT administrator")
        self.assertTrue(user_has_permission(user, "admin.write", facility=self.facility))
        self.assertFalse(user_has_permission(user, "registration.read", facility=self.facility))
        self.assertFalse(user_has_permission(user, "billing.read", facility=self.facility))

    def test_disabled_module_strips_permission(self):
        user = self.assign("Lab technologist")
        self.assertTrue(user_has_permission(user, "laboratory.write", facility=self.facility))
        set_module_enabled(self.facility, "laboratory", False)
        self.assertFalse(user_has_permission(user, "laboratory.write", facility=self.facility))
        set_module_enabled(self.facility, "laboratory", True)
        self.assertTrue(user_has_permission(user, "laboratory.write", facility=self.facility))

    def test_cannot_disable_admin(self):
        from apps.core.errors import ModuleLockedError

        with self.assertRaises(ModuleLockedError):
            set_module_enabled(self.facility, "admin", False)
        self.assertTrue(is_module_enabled(self.facility, "admin"))

    def test_department_scope_blocks_other_department(self):
        med = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        surg = Department.objects.create(facility=self.facility, code="SURG", name="Surgery")
        user = User.objects.create_user(username="doc", password="x")
        from apps.identity.models import StaffProfile

        StaffProfile.objects.create(
            staff_code="S-DOC", full_name="doc", user=user, facility=self.facility, department=med
        )
        RoleAssignment.objects.create(
            user=user,
            group=Group.objects.get(name="Doctor"),
            facility=self.facility,
            department=med,
            valid_from=date(2026, 1, 1),
        )
        self.assertTrue(user_has_permission(user, "emr.write", facility=self.facility, department=med))
        self.assertFalse(user_has_permission(user, "emr.write", facility=self.facility, department=surg))

    def test_catalogued_permissions_match_seed(self):
        doctor = permissions_for_role("Doctor")
        self.assertIn("emr.write", doctor)
        self.assertIn("laboratory.read", doctor)
        self.assertNotIn("admin.write", doctor)

    def test_all_predefined_role_grants_match_the_matrix(self):
        for role in ROLE_MATRIX:
            with self.subTest(role=role):
                group = Group.objects.get(name=role)
                expected = permissions_for_role(role)
                actual = set(
                    RolePermission.objects.filter(group=group).values_list("permission__code", flat=True)
                )
                self.assertSetEqual(actual, expected)


class RbacApiTests(APITestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="C03", name="City", group_code="A01")
        sync_rbac()
        self.it = self._user("it", "IT administrator")
        self.doctor = self._user("doc", "Doctor")
        self.client.force_authenticate(self.it)
        self.client.defaults["HTTP_X_FACILITY_CODE"] = "C03"

    def _user(self, username, role):
        user = User.objects.create_user(username=username, password="x")
        RoleAssignment.objects.create(
            user=user,
            group=Group.objects.get(name=role),
            facility=self.facility,
            valid_from=date(2026, 1, 1),
        )
        return user

    def test_it_admin_toggles_a_module(self):
        listed = self.client.get("/api/v1/modules/")
        self.assertEqual(listed.status_code, 200)
        radiology = next(row for row in listed.data if row["code"] == "radiology")
        self.assertFalse(radiology["is_enabled"])

        off = self.client.patch("/api/v1/modules/pharmacy/", {"is_enabled": False}, format="json")
        self.assertEqual(off.status_code, 200)
        self.assertFalse(off.data["is_enabled"])
        event = SecurityAuditEvent.objects.get(action="module.toggled")
        self.assertEqual(event.facility, self.facility)
        self.assertEqual(event.metadata, {"before": True, "after": False})

        locked = self.client.patch("/api/v1/modules/admin/", {"is_enabled": False}, format="json")
        self.assertEqual(locked.status_code, 400)

    def test_doctor_cannot_toggle_modules(self):
        self.client.force_authenticate(self.doctor)
        response = self.client.patch("/api/v1/modules/pharmacy/", {"is_enabled": False}, format="json")
        self.assertEqual(response.status_code, 403)

    def test_me_lists_permissions_and_hides_disabled_modules(self):
        self.client.force_authenticate(self.doctor)
        set_module_enabled(self.facility, "laboratory", False)
        me = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me.data["facility"], "C03")
        self.assertIn("emr.write", me.data["permissions"])
        self.assertNotIn("laboratory.read", me.data["permissions"])
        flags = {row["code"]: row["is_enabled"] for row in me.data["modules"]}
        self.assertTrue(flags["emr"])
        self.assertFalse(flags["laboratory"])
        self.assertFalse(flags["emergency"])

    def test_matrix_is_admin_only(self):
        ok = self.client.get("/api/v1/rbac/matrix/")
        self.assertEqual(ok.status_code, 200)
        doctor_row = next(row for row in ok.data if row["role"] == "Doctor")
        self.assertIn("emr.write", doctor_row["permissions"])

        self.client.force_authenticate(self.doctor)
        self.assertEqual(self.client.get("/api/v1/rbac/matrix/").status_code, 403)

    def test_check_endpoint(self):
        self.client.force_authenticate(self.doctor)
        yes = self.client.get("/api/v1/rbac/check/", {"permission": "emr.write"})
        no = self.client.get("/api/v1/rbac/check/", {"permission": "admin.write"})
        self.assertTrue(yes.data["allowed"])
        self.assertFalse(no.data["allowed"])

    def test_inactive_staff_is_denied_with_existing_jwt_and_direct_permission_check(self):
        login = self.client.post("/api/v1/auth/login/", {
            "username": "doc", "password": "LocalDemo!2026",
        }, format="json")
        self.assertEqual(login.status_code, 200, login.data)
        self.doctor.staff_profile.status = "left"
        self.doctor.staff_profile.save(update_fields=["status"])
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login.data['access']}")
        self.client.force_authenticate(user=None)
        denied = self.client.get("/api/v1/rbac/check/", {"permission": "emr.read"})
        self.assertEqual(denied.status_code, 401)
        self.client.force_authenticate(self.doctor)
        check = self.client.get("/api/v1/rbac/check/", {"permission": "emr.read"})
        self.assertFalse(check.data["allowed"])

    def test_inactive_facility_invalidates_existing_role_assignments(self):
        self.facility.is_active = False
        self.facility.save(update_fields=["is_active"])
        self.client.force_authenticate(self.doctor)
        check = self.client.get("/api/v1/rbac/check/", {"permission": "emr.read"})
        self.assertFalse(check.data["allowed"])

    def test_department_and_facility_scope_are_enforced_by_direct_permission_check(self):
        med = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        Department.objects.create(facility=self.facility, code="SURG", name="Surgery")
        today = date.today()
        department_doctor = self._user("deptdoc", "Doctor", department=med)
        self.client.force_authenticate(department_doctor)
        self.client.credentials()
        self.assertTrue(self.client.get("/api/v1/rbac/check/", {"permission": "emr.write"}).data["allowed"])
        denied = self.client.get(
            "/api/v1/rbac/check/", {"permission": "emr.write", "department": "SURG", "facility": self.facility.code}
        )
        self.assertFalse(denied.data["allowed"])
        other = Facility.objects.create(code="D04", name="Other", group_code="D04")
        self.client.defaults.pop("HTTP_X_FACILITY_CODE", None)
        denied_other = self.client.get(
            "/api/v1/rbac/check/", {"permission": "emr.write", "facility": other.code}
        )
        self.assertFalse(denied_other.data["allowed"])

    def _user(self, username, role, department=None):
        user = User.objects.create_user(username=username, password="LocalDemo!2026")
        from apps.identity.models import StaffProfile

        StaffProfile.objects.create(
            staff_code=f"S-{username}", full_name=username, user=user,
            facility=self.facility, department=department,
        )
        RoleAssignment.objects.create(
            user=user,
            group=Group.objects.get(name=role),
            facility=self.facility,
            department=department,
            valid_from=date.today(),
        )
        return user

    def test_role_assignment_admin_flow_and_revocation(self):
        from apps.identity.models import StaffProfile

        admin_staff_user = User.objects.create_user(username="sysadmin", password="LocalDemo!2026")
        RoleAssignment.objects.create(
            user=admin_staff_user,
            group=Group.objects.get(name="IT administrator"),
            facility=self.facility,
            valid_from=date.today(),
        )
        StaffProfile.objects.create(
            staff_code="SYS-ADMIN", full_name="System Admin", user=admin_staff_user, facility=self.facility
        )
        target = User.objects.create_user(username="newdoctor", password="LocalDemo!2026")
        department = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        StaffProfile.objects.create(
            staff_code="DOC-1", full_name="Dr Example", user=target,
            facility=self.facility, department=department,
        )
        self.client.force_authenticate(admin_staff_user)
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        response = self.client.post("/api/v1/role-assignments/create/", {
            "staff_code": "DOC-1", "role": "Doctor", "department": "MED",
            "valid_from": "2026-01-01",
        })
        self.assertEqual(response.status_code, 201, response.data)
        self.assertTrue(SecurityAuditEvent.objects.filter(
            action="rbac.assignment.created", actor=admin_staff_user, resource_id=str(response.data["id"])
        ).exists())
        self.client.force_authenticate(target)
        self.assertTrue(self.client.get("/api/v1/rbac/check/", {"permission": "emr.write"}).data["allowed"])
        self.client.force_authenticate(admin_staff_user)
        revoked = self.client.delete(f"/api/v1/role-assignments/{response.data['id']}/")
        self.assertEqual(revoked.status_code, 204)
        self.assertTrue(SecurityAuditEvent.objects.filter(
            action="rbac.assignment.revoked", actor=admin_staff_user, resource_id=str(response.data["id"])
        ).exists())
        self.client.force_authenticate(target)
        self.assertFalse(self.client.get("/api/v1/rbac/check/", {"permission": "emr.write"}).data["allowed"])
        self.client.force_authenticate(admin_staff_user)
        replacement = self.client.post("/api/v1/role-assignments/create/", {
            "staff_code": "DOC-1", "role": "Doctor", "department": "MED",
            "valid_from": "2026-01-01",
        }, format="json")
        self.assertEqual(replacement.status_code, 201, replacement.data)
        self.assertNotEqual(replacement.data["id"], response.data["id"])
        self.assertIsNotNone(RoleAssignment.objects.get(pk=response.data["id"]).revoked_at)
        self.assertIsNone(RoleAssignment.objects.get(pk=replacement.data["id"]).revoked_at)

    def test_admin_can_edit_role_permission_grants_and_non_admin_cannot(self):
        doctor = Group.objects.get(name="Doctor")
        second_doctor = User.objects.create_user(username="doc2", password="x")
        other_facility = Facility.objects.create(code="D04", name="Other", group_code="D04")
        third_doctor = User.objects.create_user(username="doc3", password="x")
        from apps.identity.models import StaffProfile

        StaffProfile.objects.create(
            staff_code="DOC-2", full_name="Doctor 2", user=second_doctor, facility=self.facility
        )
        StaffProfile.objects.create(
            staff_code="DOC-3", full_name="Doctor 3", user=third_doctor, facility=other_facility
        )
        RoleAssignment.objects.create(
            user=second_doctor, group=doctor, facility=self.facility, valid_from=date.today()
        )
        RoleAssignment.objects.create(
            user=third_doctor, group=doctor, facility=other_facility, valid_from=date.today()
        )
        self.client.force_authenticate(self.it)
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        response = self.client.put(
            "/api/v1/roles/Doctor/permissions/",
            {"permissions": ["emr.read"]},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(set(response.data["permissions"]), {"emr.read"})
        for assigned_user, assigned_facility in (
            (self.doctor, self.facility),
            (second_doctor, self.facility),
            (third_doctor, other_facility),
        ):
            self.assertTrue(user_has_permission(assigned_user, "emr.read", facility=assigned_facility))
            self.assertFalse(user_has_permission(assigned_user, "emr.write", facility=assigned_facility))
        audit = RolePermissionChange.objects.get(group=doctor)
        self.assertEqual(audit.changed_by, self.it)
        self.assertEqual(audit.scope, "global")
        self.assertTrue(SecurityAuditEvent.objects.filter(
            action="rbac.permissions.changed", actor=self.it, resource_id=str(doctor.pk)
        ).exists())
        self.assertIn("emr.write", audit.permissions_before)
        self.assertEqual(audit.permissions_after, ["emr.read"])
        self.assertEqual(RolePermissionCustomization.objects.get(group=doctor).customized_by, self.it)
        audit_response = self.client.get("/api/v1/role-permission-changes/")
        self.assertEqual(audit_response.status_code, 200)
        self.assertEqual(audit_response.data[0]["role"], "Doctor")
        self.assertEqual(audit_response.data[0]["scope"], "global")
        sync_rbac()
        for assigned_user, assigned_facility in (
            (self.doctor, self.facility),
            (second_doctor, self.facility),
            (third_doctor, other_facility),
        ):
            self.assertFalse(user_has_permission(assigned_user, "emr.write", facility=assigned_facility))
        invalid = self.client.put(
            "/api/v1/roles/Doctor/permissions/", {"permissions": ["made_up.read"]}, format="json"
        )
        self.assertEqual(invalid.status_code, 400)
        self.assertEqual(RolePermissionChange.objects.filter(group=doctor).count(), 1)
        self.client.force_authenticate(self.doctor)
        denied = self.client.put("/api/v1/roles/Doctor/permissions/", {"permissions": []}, format="json")
        self.assertEqual(denied.status_code, 403)

    def test_assignment_future_and_expired_dates_are_enforced_through_api(self):
        from datetime import timedelta

        from apps.identity.models import StaffProfile

        today = date.today()
        users = []
        for username, start, end in (
            ("future-doc", today + timedelta(days=2), None),
            ("expired-doc", today - timedelta(days=10), today - timedelta(days=1)),
        ):
            user = User.objects.create_user(username=username, password="x")
            StaffProfile.objects.create(
                staff_code=username.upper(), full_name=username, user=user,
                facility=self.facility,
            )
            users.append((user, start, end))
        self.client.force_authenticate(self.it)
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        for user, start, end in users:
            with self.subTest(user=user.username):
                body = {
                    "staff_code": user.staff_profile.staff_code,
                    "role": "Doctor",
                    "valid_from": start.isoformat(),
                }
                if end:
                    body["valid_to"] = end.isoformat()
                created = self.client.post("/api/v1/role-assignments/create/", body, format="json")
                self.assertEqual(created.status_code, 201, created.data)
                self.client.force_authenticate(user)
                check = self.client.get("/api/v1/rbac/check/", {"permission": "emr.read"})
                self.assertFalse(check.data["allowed"])
                self.client.force_authenticate(self.it)
