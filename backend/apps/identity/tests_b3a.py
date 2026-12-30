from datetime import timedelta

from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework.test import APITestCase

from apps.core.models import Department, Facility, SecurityAuditEvent
from .delegation import role_is_delegatable
from .models import ModulePermission, RoleAssignment, RolePermission, RolePermissionCustomization, StaffProfile, User
from .rbac import sync_rbac


class DelegationSecurityTests(APITestCase):
    def setUp(self):
        self.facility = Facility.objects.create(code="B31", name="Test hospital", group_code="A01")
        self.other = Facility.objects.create(code="B32", name="Other hospital", group_code="A01")
        self.med = Department.objects.create(facility=self.facility, code="MED", name="Medicine")
        self.surg = Department.objects.create(facility=self.facility, code="SURG", name="Surgery")
        sync_rbac()
        self.facility_admin = self.staff("admin", "Hospital administrator")
        self.dept_admin = self.staff("dept", "Hospital administrator", self.med)
        self.doctor = self.staff("doctor", "Doctor", self.med)
        self.nurse = self.staff("nurse", "Nurse", self.surg)
        self.it = self.staff("it", "IT administrator")
        self.root = User.objects.create_superuser(username="root", password="Test-only-strong-password")
        StaffProfile.objects.create(user=self.root, staff_code="ROOT", full_name="Root", facility=self.facility)
        RoleAssignment.objects.create(user=self.root, group=Group.objects.get(name="Hospital administrator"),
                                      facility=self.facility, valid_from=timezone.localdate())
        self.client.credentials(HTTP_X_FACILITY_CODE="B31")
        self.client.force_authenticate(self.facility_admin)

    def staff(self, name, role, department=None):
        user = User.objects.create_user(username=name, email=name + "@example.test")
        StaffProfile.objects.create(staff_code=name, user=user, full_name=name,
                                    facility=self.facility, department=department, email=name + "@example.test")
        RoleAssignment.objects.create(user=user, group=Group.objects.get(name=role),
                                      facility=self.facility, department=department,
                                      valid_from=timezone.localdate())
        return user

    def assign(self, target, role, department=""):
        return self.client.post("/api/v1/role-assignments/create/", {
            "staff_code": target, "role": role, "department": department,
        }, format="json")

    def test_global_edits_and_history_require_system_superuser(self):
        url = "/api/v1/roles/Doctor/permissions/"
        self.assertEqual(self.client.put(url, {"permissions": []}, format="json").status_code, 403)
        self.assertEqual(self.client.get("/api/v1/role-permission-changes/").status_code, 403)
        self.client.force_authenticate(self.root)
        self.assertEqual(self.client.put(url, {"permissions": []}, format="json").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/role-permission-changes/").status_code, 200)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="rbac.permissions.changed", actor=self.root).exists())

    def test_privileged_and_self_assignment_denied(self):
        self.assertEqual(self.assign("doctor", "IT administrator", "MED").status_code, 403)
        self.assertEqual(self.assign("admin", "Doctor").status_code, 403)
        self.assertEqual(self.assign("doctor", "Nurse", "MED").status_code, 201)
        self.client.force_authenticate(self.root)
        self.assertEqual(self.assign("doctor", "IT administrator", "MED").status_code, 201)

    def test_department_cannot_cross_scope_or_grant_facility_roles(self):
        self.client.force_authenticate(self.dept_admin)
        self.assertEqual(self.assign("doctor", "Nurse", "MED").status_code, 201)
        self.assertEqual(self.assign("doctor", "Front office").status_code, 403)
        self.assertEqual(self.assign("nurse", "Doctor", "SURG").status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE="B32")
        self.assertEqual(self.client.get("/api/v1/staff/").status_code, 403)

    def test_department_lists_and_account_mutations_are_scoped(self):
        self.client.force_authenticate(self.dept_admin)
        rows = self.client.get("/api/v1/staff/accounts/").data
        self.assertEqual({row["staff_code"] for row in rows}, {"dept", "doctor"})
        self.assertEqual(self.client.patch("/api/v1/staff/accounts/nurse/", {"full_name": "changed"}, format="json").status_code, 403)
        self.assertEqual(self.client.patch("/api/v1/staff/accounts/nurse/status/", {"is_active": False}, format="json").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/staff/accounts/nurse/password-reset-link/").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/departments/create/", {"code": "X", "name": "X"}, format="json").status_code, 403)
        self.assertEqual(self.client.patch("/api/v1/modules/pharmacy/", {"is_enabled": False}, format="json").status_code, 403)
        self.assertEqual(self.client.get("/api/v1/security-events/").status_code, 403)

    def test_protected_accounts_cannot_be_modified_or_revoked(self):
        self.it.is_superuser = True
        self.it.save(update_fields=["is_superuser"])
        assignment = RoleAssignment.objects.get(user=self.it)
        for code in ("it", "admin"):
            self.assertEqual(self.client.patch(f"/api/v1/staff/accounts/{code}/status/", {"is_active": False}, format="json").status_code, 403)
            self.assertEqual(self.client.patch(f"/api/v1/staff/accounts/{code}/", {"email": "x@example.test"}, format="json").status_code, 403)
            self.assertEqual(self.client.post(f"/api/v1/staff/accounts/{code}/password-reset-link/").status_code, 403)
        self.assertEqual(self.client.delete(f"/api/v1/role-assignments/{assignment.pk}/").status_code, 403)
        self.it.refresh_from_db()
        self.assertTrue(self.it.is_active)

    def test_customized_role_cannot_be_delegated_or_managed(self):
        group = Group.objects.get(name="Doctor")
        permission = ModulePermission.objects.get(code="admin.write")
        RolePermission.objects.get_or_create(group=group, permission=permission)
        self.assertFalse(role_is_delegatable("Doctor"))
        self.assertEqual(self.assign("nurse", "Doctor", "SURG").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/staff/accounts/doctor/password-reset-link/").status_code, 403)

    def test_department_cannot_revoke_facility_or_other_department(self):
        self.client.force_authenticate(self.dept_admin)
        assignment = RoleAssignment.objects.get(user=self.nurse)
        self.assertEqual(self.client.delete(f"/api/v1/role-assignments/{assignment.pk}/").status_code, 403)
        self.assertIsNone(RoleAssignment.objects.get(pk=assignment.pk).revoked_at)

    def test_onboarding_cannot_create_privileged_or_outside_department(self):
        data = {"staff_code": "new", "username": "new", "email": "new@example.test",
                "full_name": "New staff", "email_confirmed": True, "role": "IT administrator", "department": "MED"}
        self.assertEqual(self.client.post("/api/v1/staff/accounts/", data, format="json").status_code, 403)
        self.client.force_authenticate(self.dept_admin)
        data.update(role="Doctor", department="SURG")
        self.assertEqual(self.client.post("/api/v1/staff/accounts/", data, format="json").status_code, 403)
        data["department"] = "MED"
        self.assertEqual(self.client.post("/api/v1/staff/accounts/", data, format="json").status_code, 201)

    def test_expired_and_revoked_grants_do_not_authorize(self):
        assignment = RoleAssignment.objects.get(user=self.dept_admin)
        assignment.revoked_at = timezone.now()
        assignment.save()
        expired = RoleAssignment.objects.create(
            user=self.dept_admin, group=assignment.group, facility=assignment.facility,
            department=assignment.department, valid_from=timezone.localdate() - timedelta(days=5),
            valid_to=timezone.localdate() - timedelta(days=1),
        )
        self.client.force_authenticate(self.dept_admin)
        self.assertEqual(self.client.get("/api/v1/staff/").status_code, 403)
        expired.revoked_at = timezone.now()
        expired.save()
        self.assertEqual(self.client.get("/api/v1/staff/").status_code, 403)

    def test_sync_preserves_customizations_and_reconciles_defaults(self):
        group = Group.objects.get(name="Doctor")
        RolePermissionCustomization.objects.create(group=group, customized_by=self.root)
        RolePermission.objects.filter(group=group).delete()
        nurse = Group.objects.get(name="Nurse")
        extra = ModulePermission.objects.get(code="admin.write")
        RolePermission.objects.get_or_create(group=nurse, permission=extra)
        sync_rbac()
        sync_rbac()
        self.assertFalse(RolePermission.objects.filter(group=group).exists())
        self.assertFalse(RolePermission.objects.filter(group=nurse, permission=extra).exists())

    def test_django_privileged_account_is_protected(self):
        from django.contrib.auth.models import Permission
        self.doctor.user_permissions.add(Permission.objects.order_by("pk").first())
        self.assertEqual(self.client.post("/api/v1/staff/accounts/doctor/password-reset-link/").status_code, 403)
        self.doctor.refresh_from_db()
        self.assertFalse(self.doctor.must_change_password)

    def test_department_clinical_lists_exclude_other_departments(self):
        self.client.force_authenticate(self.dept_admin)
        response = self.client.get("/api/v1/clinical-setup/practitioners/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual({row["staff_code"] for row in response.data}, {"doctor"})

    def test_facility_admin_can_manage_ordinary_account(self):
        response = self.client.patch("/api/v1/staff/accounts/doctor/", {"full_name": "Updated"}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(StaffProfile.objects.get(user=self.doctor).full_name, "Updated")
        self.assertEqual(self.client.post("/api/v1/staff/accounts/doctor/password-reset-link/", {"email_confirmed": True, "identity_verified": True}, format="json").status_code, 200)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="staff.password_reset_link.issued").exists())
