"""Portal account Admin is a scoped, read-only diagnostic surface."""
from datetime import date

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Department, Facility
from apps.core.modules import set_module_enabled
from apps.identity.models import RoleAssignment, RolePermission, StaffProfile
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient
from apps.patients.services import register_patient

from .models import PatientAccount


class PortalAdminSecurityTests(TestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main Hospital", group_code="A01")
        self.other = Facility.objects.create(code="B02", name="Branch Hospital", group_code="B02")
        self.department = Department.objects.create(facility=self.facility, code="OPD", name="Outpatients")
        set_module_enabled(self.facility, "portal", True)
        set_module_enabled(self.other, "portal", True)
        self.role = Group.objects.get(name="Hospital administrator")
        self.admin = self.staff("portal-admin", self.role)
        self.grant_model(self.admin, "view", "add", "change", "delete")
        self.visible = self.account("Visible Example", self.facility, "visible@example.test")
        self.foreign = self.account("Foreign Example", self.other, "foreign@example.test")
        self.restricted = self.account("Restricted Example", self.facility, "restricted@example.test")
        Patient.objects.filter(pk=self.restricted.patient_id).update(is_restricted=True)
        self.merged = self.account("Merged Example", self.facility, "merged@example.test")
        Patient.objects.filter(pk=self.merged.patient_id).update(
            status=Patient.Status.MERGED, merged_into=self.visible.patient,
        )
        self.headers = {"HTTP_X_FACILITY_CODE": "A01"}

    def staff(self, name, role=None, department=None):
        user = get_user_model().objects.create_user(username=name, is_staff=True)
        StaffProfile.objects.create(
            user=user, staff_code=name, full_name=name, facility=self.facility, department=department,
        )
        if role:
            RoleAssignment.objects.create(
                user=user, group=role, facility=self.facility, department=department,
                valid_from=timezone.localdate(),
            )
        return user

    def grant_model(self, user, *actions):
        content_type = ContentType.objects.get_for_model(PatientAccount)
        user.user_permissions.add(*Permission.objects.filter(
            content_type=content_type, codename__in=[f"{action}_patientaccount" for action in actions],
        ))

    def account(self, name, facility, email):
        patient = register_patient(
            facility=facility, data={"name": name, "sex": "F", "dob": date(1990, 1, 1)},
            registered_by=None,
        )
        user = get_user_model().objects.create_user(username=email)
        return PatientAccount.objects.create(user=user, patient=patient, email=email, consent_at=timezone.now())

    @staticmethod
    def url(action, pk=None):
        name = f"admin:portal_patientaccount_{action}"
        return reverse(name, args=[pk]) if pk is not None else reverse(name)

    def test_facility_wide_authorized_read_is_minimal(self):
        self.client.force_login(self.admin)
        listing = self.client.get(self.url("changelist"), **self.headers)
        detail = self.client.get(self.url("change", self.visible.pk), **self.headers)
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(list(listing.context["cl"].result_list.values_list("pk", flat=True)), [self.visible.pk])
        for response in (listing, detail):
            self.assertNotContains(response, self.visible.email)
            self.assertNotContains(response, self.visible.patient.name)
            self.assertNotContains(response, self.visible.user.username)
            self.assertNotContains(response, self.visible.patient.uhid)
        self.assertEqual(self.client.get(self.url("history", self.visible.pk), **self.headers).status_code, 403)

    def test_staff_and_django_permissions_alone_are_insufficient(self):
        user = self.staff("unassigned")
        self.grant_model(user, "view", "change")
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url("changelist"), **self.headers).status_code, 403)
        self.assertEqual(self.client.get(self.url("change", self.visible.pk), **self.headers).status_code, 403)

    def test_django_view_permission_is_required_even_with_change(self):
        user = self.staff("no-view", self.role)
        self.grant_model(user, "change")
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url("changelist"), **self.headers).status_code, 403)

    def test_both_hms_permissions_are_required(self):
        from apps.identity.models import ModulePermission

        for index, missing in enumerate(("admin.read", "portal.read", "registration.read")):
            with self.subTest(missing=missing):
                role = Group.objects.create(name=f"missing-{missing}")
                for code in ("admin.read", "portal.read", "registration.read"):
                    if code != missing:
                        RolePermission.objects.create(group=role, permission=ModulePermission.objects.get(code=code))
                user = self.staff(f"missing-{index}", role)
                self.grant_model(user, "view")
                self.client.force_login(user)
                self.assertEqual(self.client.get(self.url("changelist"), **self.headers).status_code, 403)

    def test_department_only_grant_and_explicit_department_are_denied(self):
        user = self.staff("department-admin", self.role, self.department)
        self.grant_model(user, "view")
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url("changelist"), **self.headers).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(
            self.url("changelist"), HTTP_X_FACILITY_CODE="A01", HTTP_X_DEPARTMENT_CODE="OPD",
        ).status_code, 403)

    def test_department_admin_cannot_use_facility_wide_clinical_grants(self):
        from apps.identity.models import ModulePermission

        role = Group.objects.create(name="Portal clinical reader")
        for code in ("portal.read", "registration.read"):
            RolePermission.objects.create(group=role, permission=ModulePermission.objects.get(code=code))
        user = self.staff("mixed-scope", role)
        RoleAssignment.objects.create(
            user=user, group=self.role, facility=self.facility, department=self.department,
            valid_from=timezone.localdate(),
        )
        # Isolate the admin grant so portal and registration remain facility-wide.
        admin_only = Group.objects.create(name="Department admin reader")
        RolePermission.objects.create(group=admin_only, permission=ModulePermission.objects.get(code="admin.read"))
        assignment = RoleAssignment.objects.get(user=user, group=self.role)
        assignment.revoked_at = timezone.now()
        assignment.save(update_fields=["revoked_at"])
        RoleAssignment.objects.create(user=user, group=admin_only, facility=self.facility,
                                      department=self.department,
                                      valid_from=timezone.localdate())
        self.grant_model(user, "view")
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url("changelist"), **self.headers).status_code, 403)

    def test_foreign_restricted_and_merged_details_are_invisible(self):
        self.client.force_login(self.admin)
        for account in (self.foreign, self.restricted, self.merged):
            with self.subTest(account=account.pk):
                response = self.client.get(self.url("change", account.pk), **self.headers)
                self.assertEqual(response.status_code, 302)
                self.assertEqual(response.url, reverse("admin:index"))
        self.assertEqual(self.client.get(self.url("changelist"), HTTP_X_FACILITY_CODE="B02").status_code, 403)
        self.assertEqual(self.client.get(self.url("changelist") + "?facility=B02").status_code, 403)

    def test_direct_and_bulk_mutations_cannot_change_account(self):
        self.client.force_login(self.admin)
        original = (self.visible.user_id, self.visible.patient_id, self.visible.email,
                    self.visible.is_verified, self.visible.is_active)
        payload = {
            "user": self.foreign.user_id, "patient": self.foreign.patient_id,
            "email": "changed@example.test", "is_verified": "on", "is_active": "",
            "_save": "Save",
        }
        for action, pk in (("add", None), ("change", self.visible.pk), ("delete", self.visible.pk)):
            with self.subTest(action=action):
                self.assertEqual(self.client.post(self.url(action, pk), payload, **self.headers).status_code, 403)
        self.assertEqual(self.client.get(self.url("add"), **self.headers).status_code, 403)
        self.assertEqual(self.client.get(self.url("delete", self.visible.pk), **self.headers).status_code, 403)
        self.assertEqual(self.client.post(self.url("changelist"), {
            "action": "delete_selected", "_selected_action": str(self.visible.pk),
        }, **self.headers).status_code, 200)
        self.visible.refresh_from_db()
        self.assertEqual((self.visible.user_id, self.visible.patient_id, self.visible.email,
                          self.visible.is_verified, self.visible.is_active), original)

    def test_no_editable_relationship_widgets_or_actions(self):
        from django.contrib import admin

        model_admin = admin.site._registry[PatientAccount]
        self.assertIsNone(model_admin.actions)
        self.assertEqual(model_admin.raw_id_fields, ())
        self.assertEqual(model_admin.autocomplete_fields, ())
        self.assertEqual(model_admin.get_inline_instances(None), [])
        self.assertFalse(model_admin.has_add_permission(None))
        self.assertFalse(model_admin.has_change_permission(None))
        self.assertFalse(model_admin.has_delete_permission(None))
        self.assertTrue(set(model_admin.fields).isdisjoint({"user", "patient", "phone", "email"}))

    def test_hidden_contact_fields_cannot_be_probed_through_list_filters(self):
        self.client.force_login(self.admin)
        for lookup in ("email", "phone", "patient__uhid", "user__username"):
            with self.subTest(lookup=lookup):
                response = self.client.get(self.url("changelist"), {lookup: "probe"}, **self.headers)
                self.assertEqual(response.status_code, 400)
        response = self.client.get(self.url("changelist"), {"is_active__exact": "1"}, **self.headers)
        self.assertEqual(response.status_code, 200)
