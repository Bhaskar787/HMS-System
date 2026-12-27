from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse

from apps.core.models import (
    Department,
    District,
    Facility,
    FacilityModule,
    LocalLevel,
    Module,
    NumberSeries,
    Province,
    SecurityAuditEvent,
)
from apps.identity.models import RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac


CORE_MODELS = (
    Facility,
    Department,
    Province,
    District,
    LocalLevel,
    Module,
    FacilityModule,
    NumberSeries,
    SecurityAuditEvent,
)


class CoreAdminSecurityTests(TestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main Hospital", group_code="A01")
        self.other_facility = Facility.objects.create(code="B02", name="Branch Hospital", group_code="B02")
        self.department = Department.objects.create(
            facility=self.facility, code="MED", name="Medicine"
        )
        self.other_department = Department.objects.create(
            facility=self.other_facility, code="MED", name="Medicine"
        )
        sync_rbac()
        self.user = get_user_model().objects.create_user(
            username="core-admin", password="test", is_staff=True
        )
        StaffProfile.objects.create(
            staff_code="CORE-ADMIN", full_name="Core Admin", user=self.user,
            facility=self.facility, department=self.department,
        )
        RoleAssignment.objects.create(
            user=self.user,
            group=Group.objects.get(name="Hospital administrator"),
            facility=self.facility,
            valid_from=date.today(),
        )
        self.grant_view_permissions(self.user, *CORE_MODELS)

        self.province = Province.objects.create(name="Test Province", name_local="परीक्षण")
        self.district = District.objects.create(province=self.province, name="Test District")
        self.local_level = LocalLevel.objects.create(
            district=self.district, name="Test Municipality",
            kind=LocalLevel.Kind.MUNICIPALITY, ward_count=10,
        )
        self.module = Module.objects.get(code="appointments")
        self.disabled_module = Module.objects.get(code="portal")
        FacilityModule.objects.filter(
            facility=self.facility, module=self.disabled_module
        ).update(is_enabled=False)
        self.module_flag = FacilityModule.objects.get(facility=self.facility, module=self.module)
        self.disabled_module_flag = FacilityModule.objects.get(
            facility=self.facility, module=self.disabled_module
        )
        self.series = NumberSeries.objects.create(
            scope=self.facility.group_code, series_type="UHID", current_value=7
        )
        self.other_series = NumberSeries.objects.create(
            scope=self.other_facility.group_code, series_type="UHID", current_value=19
        )
        self.event = SecurityAuditEvent.objects.create(
            actor=self.user, facility=self.facility, action="test.audit.event",
            resource_type="patient", resource_id="patient-private-id",
            result=SecurityAuditEvent.Result.SUCCESS,
            remote_addr="192.0.2.18", metadata={"secret": "private-audit-payload"},
        )
        self.other_event = SecurityAuditEvent.objects.create(
            actor=self.user, facility=self.other_facility, action="other.facility.event",
            resource_type="user", resource_id="cross-facility-id",
            result=SecurityAuditEvent.Result.FAILURE,
        )
        self.global_event = SecurityAuditEvent.objects.create(
            actor=self.user, action="global.event", resource_type="auth",
            result=SecurityAuditEvent.Result.FAILURE,
        )

        # Give the test caller every Django model permission so denials prove
        # that the admin classes themselves enforce immutability.
        self.grant_all_model_permissions(self.user, *CORE_MODELS)

    def grant_view_permissions(self, user, *models):
        content_types = ContentType.objects.get_for_models(*models).values()
        permissions = Permission.objects.filter(
            content_type__in=content_types,
            codename__in=[f"view_{model._meta.model_name}" for model in models],
        )
        user.user_permissions.add(*permissions)

    def grant_all_model_permissions(self, user, *models):
        content_types = ContentType.objects.get_for_models(*models).values()
        permissions = Permission.objects.filter(
            content_type__in=content_types,
            codename__in=[
                f"{action}_{model._meta.model_name}"
                for model in models
                for action in ("view", "add", "change", "delete")
            ],
        )
        user.user_permissions.add(*permissions)

    def login(self, user=None):
        self.client.force_login(user or self.user)
        return {"HTTP_X_FACILITY_CODE": "A01"}

    @staticmethod
    def url(model, view, pk=None):
        name = f"admin:{model._meta.app_label}_{model._meta.model_name}_{view}"
        return reverse(name, args=(pk,)) if pk is not None else reverse(name)

    def test_is_staff_and_model_view_permissions_without_hms_admin_grant_are_denied(self):
        user = get_user_model().objects.create_user(
            username="unassigned-core-admin", password="test", is_staff=True
        )
        self.grant_view_permissions(user, *CORE_MODELS)
        self.client.force_login(user)
        for model in CORE_MODELS:
            with self.subTest(model=model.__name__):
                self.assertEqual(self.client.get(self.url(model, "changelist")).status_code, 403)

    def test_facility_department_module_and_flag_lists_are_scoped(self):
        headers = self.login()
        for model, expected in (
            (Facility, {self.facility.pk}),
            (Department, {self.department.pk}),
            (FacilityModule, set(FacilityModule.objects.filter(facility=self.facility).values_list("pk", flat=True))),
        ):
            with self.subTest(model=model.__name__):
                response = self.client.get(self.url(model, "changelist"), **headers)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(set(response.context["cl"].result_list.values_list("pk", flat=True)), expected)

        modules = self.client.get(self.url(Module, "changelist"), **headers)
        self.assertEqual(modules.status_code, 200)
        self.assertTrue(modules.context["cl"].result_list.filter(pk="appointments").exists())
        self.assertTrue(modules.context["cl"].result_list.filter(pk="portal").exists())
        self.assertTrue(modules.context["cl"].result_list.filter(pk="admin").exists())
        self.assertFalse(self.disabled_module_flag.is_enabled)
        self.assertTrue(
            FacilityModule.objects.get(facility=self.facility, module_id="admin").is_enabled
        )
        self.assertFalse(modules.context["cl"].result_list.filter(pk="unknown-module").exists())

        foreign = self.client.get(self.url(Department, "changelist") + "?facility=B02")
        self.assertEqual(foreign.status_code, 403)
        detail = self.client.get(self.url(Facility, "change", self.other_facility.pk), **headers)
        self.assertEqual(detail.status_code, 302)
        self.assertEqual(detail.url, reverse("admin:index"))

    def test_geographic_reference_hierarchy_is_viewable_but_not_editable(self):
        headers = self.login()
        for model, obj in (
            (Province, self.province), (District, self.district), (LocalLevel, self.local_level)
        ):
            with self.subTest(model=model.__name__):
                listing = self.client.get(self.url(model, "changelist"), **headers)
                detail = self.client.get(self.url(model, "change", obj.pk), **headers)
                self.assertEqual(listing.status_code, 200)
                self.assertEqual(detail.status_code, 200)
                self.assertEqual(
                    self.client.post(self.url(model, "change", obj.pk), {"name": "Changed", "_save": "Save"}, **headers).status_code,
                    403,
                )
                self.assertEqual(self.client.post(self.url(model, "delete", obj.pk), {"post": "yes"}, **headers).status_code, 403)
                self.assertEqual(self.client.get(self.url(model, "add"), **headers).status_code, 403)

    def test_number_series_cannot_be_added_changed_deleted_or_seen_across_facilities(self):
        headers = self.login()
        url = self.url(NumberSeries, "changelist")
        listing = self.client.get(url, **headers)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(
            set(listing.context["cl"].result_list.values_list("pk", flat=True)),
            {self.series.pk},
        )
        self.assertEqual(self.client.get(self.url(NumberSeries, "add"), **headers).status_code, 403)
        detail_url = self.url(NumberSeries, "change", self.series.pk)
        self.assertEqual(self.client.get(detail_url, **headers).status_code, 200)
        self.assertEqual(self.client.post(detail_url, {"current_value": 0, "_save": "Save"}, **headers).status_code, 403)
        self.assertEqual(self.client.get(self.url(NumberSeries, "delete", self.series.pk), **headers).status_code, 403)
        self.assertEqual(self.series.current_value, 7)
        self.assertTrue(NumberSeries.objects.filter(pk=self.other_series.pk).exists())

    def test_number_series_is_visible_with_admin_read_without_admin_write(self):
        from apps.identity.models import ModulePermission, RolePermission

        reader_role, _ = Group.objects.get_or_create(name="Number series read-only test role")
        RolePermission.objects.get_or_create(
            group=reader_role,
            permission=ModulePermission.objects.get(code="admin.read"),
        )
        reader = get_user_model().objects.create_user(
            username="number-series-reader", password="test", is_staff=True
        )
        StaffProfile.objects.create(
            staff_code="SERIES-READER", full_name="Series Reader", user=reader,
            facility=self.facility,
        )
        RoleAssignment.objects.create(
            user=reader, group=reader_role, facility=self.facility,
            valid_from=date.today(),
        )
        self.grant_view_permissions(reader, NumberSeries)
        self.client.force_login(reader)
        listing = self.client.get(self.url(NumberSeries, "changelist"), HTTP_X_FACILITY_CODE="A01")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(
            set(listing.context["cl"].result_list.values_list("pk", flat=True)),
            {self.series.pk},
        )

    def test_security_audit_is_facility_scoped_read_only_and_hides_sensitive_metadata(self):
        headers = self.login()
        url = self.url(SecurityAuditEvent, "changelist")
        listing = self.client.get(url, **headers)
        self.assertEqual(listing.status_code, 200)
        visible_ids = set(listing.context["cl"].result_list.values_list("pk", flat=True))
        self.assertEqual(visible_ids, {self.event.pk})
        self.assertNotContains(listing, "patient-private-id")
        self.assertNotContains(listing, "private-audit-payload")
        self.assertNotContains(listing, "192.0.2.18")
        self.assertEqual(self.client.get(self.url(SecurityAuditEvent, "add"), **headers).status_code, 403)
        self.assertEqual(self.client.post(self.url(SecurityAuditEvent, "change", self.event.pk), {"action": "forged", "_save": "Save"}, **headers).status_code, 403)
        self.assertEqual(self.client.get(self.url(SecurityAuditEvent, "change", self.other_event.pk), **headers).url, reverse("admin:index"))
        self.assertEqual(self.client.get(self.url(SecurityAuditEvent, "change", self.global_event.pk), **headers).url, reverse("admin:index"))
        with self.assertRaisesMessage(ValueError, "immutable"):
            SecurityAuditEvent.objects.filter(pk=self.event.pk).update(action="changed")

    def test_department_only_admin_cannot_read_unpartitioned_facility_audit(self):
        scoped = get_user_model().objects.create_user(
            username="department-auditor", password="test", is_staff=True,
        )
        StaffProfile.objects.create(
            staff_code="DEPT-AUDITOR", full_name="Department Auditor", user=scoped,
            facility=self.facility, department=self.department,
        )
        RoleAssignment.objects.create(
            user=scoped, group=Group.objects.get(name="Hospital administrator"),
            facility=self.facility, department=self.department, valid_from=date.today(),
        )
        self.grant_view_permissions(scoped, SecurityAuditEvent)
        self.client.force_login(scoped)
        headers = {"HTTP_X_FACILITY_CODE": self.facility.code}
        self.assertEqual(self.client.get(self.url(SecurityAuditEvent, "changelist"), **headers).status_code, 403)
        self.assertEqual(self.client.get(self.url(SecurityAuditEvent, "change", self.event.pk), **headers).status_code, 403)

    def test_all_registered_core_admins_disable_actions_inlines_and_foreign_key_editing(self):
        from django.contrib import admin

        for model in CORE_MODELS:
            model_admin = admin.site._registry[model]
            with self.subTest(model=model.__name__):
                self.assertIsNone(model_admin.actions)
                self.assertEqual(model_admin.get_inline_instances(None), [])
                self.assertEqual(model_admin.get_autocomplete_fields(None), ())
                self.assertEqual(model_admin.raw_id_fields, ())
                self.assertFalse(model_admin.has_add_permission(None))
                self.assertFalse(model_admin.has_change_permission(None))
                self.assertFalse(model_admin.has_delete_permission(None))

    def test_core_records_reject_direct_admin_mutations_and_bulk_delete(self):
        headers = self.login()
        entries = (
            (Facility, self.facility, {"name": "Tampered facility"}),
            (Department, self.department, {"name": "Tampered department"}),
            (FacilityModule, self.module_flag, {"is_enabled": "off"}),
            (NumberSeries, self.series, {"current_value": "0"}),
            (SecurityAuditEvent, self.event, {"action": "forged.event"}),
        )
        for model, obj, payload in entries:
            with self.subTest(model=model.__name__):
                add_url = self.url(model, "add")
                change_url = self.url(model, "change", obj.pk)
                delete_url = self.url(model, "delete", obj.pk)
                self.assertEqual(self.client.get(add_url, **headers).status_code, 403)
                self.assertEqual(self.client.post(add_url, payload, **headers).status_code, 403)
                self.assertEqual(self.client.post(change_url, {**payload, "_save": "Save"}, **headers).status_code, 403)
                self.assertEqual(self.client.get(delete_url, **headers).status_code, 403)
                self.assertEqual(self.client.post(delete_url, {"post": "yes"}, **headers).status_code, 403)
                self.client.post(
                    self.url(model, "changelist"),
                    {"action": "delete_selected", "_selected_action": str(obj.pk)},
                    **headers,
                )
                self.assertTrue(model.objects.filter(pk=obj.pk).exists())
        self.facility.refresh_from_db()
        self.department.refresh_from_db()
        self.module_flag.refresh_from_db()
        self.series.refresh_from_db()
        self.event.refresh_from_db()
        self.assertEqual(self.facility.name, "Main Hospital")
        self.assertEqual(self.department.name, "Medicine")
        self.assertTrue(self.module_flag.is_enabled)
        self.assertEqual(self.series.current_value, 7)
        self.assertEqual(self.event.action, "test.audit.event")
