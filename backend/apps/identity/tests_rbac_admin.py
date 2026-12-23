from datetime import date

from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse

from apps.core.models import Facility, Module
from .models import (
    ModulePermission,
    RoleAssignment,
    RolePermission,
    RolePermissionChange,
    RolePermissionCustomization,
    StaffProfile,
    User,
)


class RBACAdminSecurityTests(TestCase):
    def setUp(self):
        self.facility = Facility.objects.create(
            code="A01", name="Main Hospital", group_code="A01"
        )
        self.other_facility = Facility.objects.create(
            code="B02", name="Branch Hospital", group_code="A01"
        )
        self.module, _ = Module.objects.get_or_create(
            code="admin",
            defaults={
                "name": "Administration", "domain": "admin", "phase": "P1",
                "always_on": True,
            },
        )
        self.permission, _ = ModulePermission.objects.get_or_create(
            code="admin.read",
            defaults={
                "module": self.module, "action": "read", "name": "Read administration",
            },
        )
        self.role, _ = Group.objects.get_or_create(name="Hospital administrator")
        self.user = User.objects.create_user(username="role-holder", password="Pass#123")
        self.staff_admin = User.objects.create_user(
            username="rbac-staff-admin", password="Pass#123", is_staff=True
        )
        self.assignment = RoleAssignment.objects.create(
            user=self.user, group=self.role, facility=self.facility,
            valid_from=date(2026, 1, 1),
        )
        self.grant = RolePermission.objects.create(group=self.role, permission=self.permission)
        self.history = RolePermissionChange.objects.create(
            group=self.role, changed_by=self.staff_admin,
            permissions_before=[], permissions_after=["admin.read"],
        )
        self.customization = RolePermissionCustomization.objects.create(
            group=self.role, customized_by=self.staff_admin,
        )

    def grant_permissions(self, model, *codenames):
        content_type = ContentType.objects.get_for_model(model)
        permissions = Permission.objects.filter(
            content_type=content_type, codename__in=codenames
        )
        self.staff_admin.user_permissions.add(*permissions)

    @staticmethod
    def model_urls(app_label, model_name, pk):
        return {
            "list": reverse(f"admin:{app_label}_{model_name}_changelist"),
            "add": reverse(f"admin:{app_label}_{model_name}_add"),
            "change": reverse(f"admin:{app_label}_{model_name}_change", args=[pk]),
            "delete": reverse(f"admin:{app_label}_{model_name}_delete", args=[pk]),
        }

    def test_staff_without_view_permission_cannot_open_rbac_pages(self):
        self.staff_admin.is_staff = True
        self.staff_admin.save(update_fields=["is_staff"])
        self.client.force_login(self.staff_admin)

        for app_label, model_name, pk in (
            ("identity", "roleassignment", self.assignment.pk),
            ("identity", "rolepermission", self.grant.pk),
            ("identity", "modulepermission", self.permission.pk),
            ("identity", "rolepermissionchange", self.history.pk),
            ("identity", "rolepermissioncustomization", self.customization.pk),
            ("auth", "group", self.role.pk),
        ):
            with self.subTest(model=model_name):
                urls = self.model_urls(app_label, model_name, pk)
                self.assertEqual(self.client.get(urls["list"]).status_code, 403)
                self.assertEqual(self.client.get(urls["change"]).status_code, 403)

    def test_role_assignment_is_facility_scoped_and_mutations_are_denied(self):
        from django.utils import timezone

        RolePermission.objects.get_or_create(group=self.role, permission=self.permission)
        RoleAssignment.objects.create(
            user=self.staff_admin, group=self.role, facility=self.facility,
            valid_from=timezone.localdate(),
        )
        self.grant_permissions(
            RoleAssignment, "view_roleassignment", "add_roleassignment",
            "change_roleassignment", "delete_roleassignment",
        )
        StaffProfile.objects.create(
            staff_code="ADMIN-1", full_name="Facility Admin", user=self.staff_admin,
            facility=self.facility,
        )
        other_user = User.objects.create_user(username="other-holder", password="Pass#123")
        other_assignment = RoleAssignment.objects.create(
            user=other_user, group=self.role, facility=self.other_facility,
            valid_from=date(2026, 1, 1),
        )
        self.client.force_login(self.staff_admin)
        urls = self.model_urls("identity", "roleassignment", self.assignment.pk)
        other_detail_url = reverse(
            "admin:identity_roleassignment_change", args=[other_assignment.pk]
        )

        listing = self.client.get(urls["list"])
        detail = self.client.get(urls["change"])
        cross_facility_detail = self.client.get(other_detail_url)
        add = self.client.post(urls["add"], {})
        edit = self.client.post(urls["change"], {"valid_to": "2026-12-31", "_save": "Save"})
        delete = self.client.post(urls["delete"], {"post": "yes"})
        bulk_delete = self.client.post(
            urls["list"],
            {"action": "delete_selected", "_selected_action": str(self.assignment.pk)},
        )

        self.assertEqual(listing.status_code, 200)
        self.assertContains(listing, "role-holder")
        self.assertNotContains(listing, "other-holder")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(cross_facility_detail.status_code, 302)
        self.assertEqual(cross_facility_detail.url, reverse("admin:index"))
        self.assertEqual(add.status_code, 403)
        self.assertEqual(edit.status_code, 403)
        self.assertEqual(delete.status_code, 403)
        self.assertNotContains(listing, "delete_selected")
        self.assertEqual(bulk_delete.status_code, 200)
        self.assertTrue(RoleAssignment.objects.filter(pk=self.assignment.pk).exists())
        self.assertTrue(RoleAssignment.objects.filter(pk=other_assignment.pk).exists())

    def test_role_grants_permission_definitions_and_role_groups_are_immutable(self):
        self.staff_admin.is_superuser = True
        self.staff_admin.save(update_fields=["is_superuser"])
        self.grant_permissions(
            RolePermission, "view_rolepermission", "add_rolepermission",
            "change_rolepermission", "delete_rolepermission",
        )
        self.grant_permissions(
            ModulePermission, "view_modulepermission", "add_modulepermission",
            "change_modulepermission", "delete_modulepermission",
        )
        self.grant_permissions(
            Group, "view_group", "add_group", "change_group", "delete_group",
        )
        self.client.force_login(self.staff_admin)

        entries = (
            ("identity", "rolepermission", self.grant, {"group": self.role.pk}),
            ("identity", "modulepermission", self.permission, {"name": "changed"}),
            ("auth", "group", self.role, {"name": "Renamed role"}),
        )
        for app_label, model_name, obj, payload in entries:
            with self.subTest(model=model_name):
                urls = self.model_urls(app_label, model_name, obj.pk)
                listing = self.client.get(urls["list"])
                detail = self.client.get(urls["change"])
                add = self.client.post(urls["add"], payload)
                edit = self.client.post(urls["change"], {**payload, "_save": "Save"})
                delete = self.client.post(urls["delete"], {"post": "yes"})
                bulk = self.client.post(
                    urls["list"],
                    {"action": "delete_selected", "_selected_action": str(obj.pk)},
                )

                self.assertEqual(listing.status_code, 200)
                self.assertEqual(detail.status_code, 200)
                self.assertEqual(add.status_code, 403)
                self.assertEqual(edit.status_code, 403)
                self.assertEqual(delete.status_code, 403)
                self.assertNotContains(listing, "delete_selected")
                self.assertEqual(bulk.status_code, 200)
                self.assertTrue(obj.__class__.objects.filter(pk=obj.pk).exists())

        self.role.refresh_from_db()
        self.permission.refresh_from_db()
        self.assertEqual(self.role.name, "Hospital administrator")
        self.assertEqual(self.permission.name, "Read administration")
        self.assertTrue(RolePermission.objects.filter(pk=self.grant.pk).exists())

    def test_history_and_customization_are_read_only_but_available_to_authorized_users(self):
        self.staff_admin.is_superuser = True
        self.staff_admin.save(update_fields=["is_superuser"])
        self.grant_permissions(
            RolePermissionChange, "view_rolepermissionchange", "add_rolepermissionchange",
            "change_rolepermissionchange", "delete_rolepermissionchange",
        )
        self.grant_permissions(
            RolePermissionCustomization, "view_rolepermissioncustomization",
            "add_rolepermissioncustomization", "change_rolepermissioncustomization",
            "delete_rolepermissioncustomization",
        )
        self.client.force_login(self.staff_admin)

        for model_name, obj in (
            ("rolepermissionchange", self.history),
            ("rolepermissioncustomization", self.customization),
        ):
            with self.subTest(model=model_name):
                urls = self.model_urls("identity", model_name, obj.pk)
                listing = self.client.get(urls["list"])
                detail = self.client.get(urls["change"])
                add = self.client.post(urls["add"], {})
                edit = self.client.post(urls["change"], {"_save": "Save"})
                delete = self.client.post(urls["delete"], {"post": "yes"})
                bulk = self.client.post(
                    urls["list"],
                    {"action": "delete_selected", "_selected_action": str(obj.pk)},
                )

                self.assertEqual(listing.status_code, 200)
                self.assertEqual(detail.status_code, 200)
                self.assertEqual(add.status_code, 403)
                self.assertEqual(edit.status_code, 403)
                self.assertEqual(delete.status_code, 403)
                self.assertNotContains(listing, "delete_selected")
                self.assertEqual(bulk.status_code, 200)
                self.assertTrue(obj.__class__.objects.filter(pk=obj.pk).exists())

    def test_superuser_can_inspect_rbac_but_mutations_remain_disabled(self):
        superuser = User.objects.create_superuser(
            username="rbac-root", email="root@example.test", password="Pass#123"
        )
        self.client.force_login(superuser)
        urls = self.model_urls("identity", "rolepermissionchange", self.history.pk)

        self.assertEqual(self.client.get(urls["list"]).status_code, 200)
        self.assertEqual(self.client.get(urls["change"]).status_code, 200)
        self.assertEqual(self.client.post(urls["change"], {"_save": "Save"}).status_code, 403)
        self.assertEqual(self.client.post(urls["delete"], {"post": "yes"}).status_code, 403)
