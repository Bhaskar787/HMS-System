from datetime import date, time, timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.contenttypes.models import ContentType
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Department, Facility
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac
from apps.scheduling.models import DoctorSchedule
from apps.scheduling.services import weekday_of


IDENTITY_MODELS = (get_user_model(), StaffProfile, PractitionerProfile)


class RemainingIdentityAdminSecurityTests(TestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main Hospital", group_code="A01")
        self.other_facility = Facility.objects.create(code="B02", name="Branch Hospital", group_code="B02")
        self.department = Department.objects.create(
            facility=self.facility, code="MED", name="Medicine"
        )
        self.other_department = Department.objects.create(
            facility=self.facility, code="SURG", name="Surgery"
        )
        self.foreign_department = Department.objects.create(
            facility=self.other_facility, code="MED", name="Medicine"
        )
        sync_rbac()

        self.admin_user = get_user_model().objects.create_user(
            username="identity-admin", email="admin@example.test", password="test", is_staff=True
        )
        self.admin_staff = StaffProfile.objects.create(
            staff_code="ADMIN-1", full_name="Identity Admin", user=self.admin_user,
            facility=self.facility, department=self.department,
        )
        RoleAssignment.objects.create(
            user=self.admin_user,
            group=Group.objects.get(name="Hospital administrator"),
            facility=self.facility,
            department=self.department,
            valid_from=timezone.localdate(),
        )

        self.local_user, self.local_staff = self.make_staff(
            "local-doctor", "DOC-1", "Local Doctor", self.facility, self.department
        )
        self.surgery_user, self.surgery_staff = self.make_staff(
            "surgery-doctor", "DOC-2", "Surgery Doctor", self.facility, self.other_department
        )
        self.foreign_user, self.foreign_staff = self.make_staff(
            "foreign-doctor", "DOC-3", "Foreign Doctor", self.other_facility, self.foreign_department
        )
        self.inactive_user, self.inactive_staff = self.make_staff(
            "inactive-doctor", "DOC-4", "Inactive Doctor", self.facility, self.department
        )
        self.inactive_user.is_active = False
        self.inactive_user.save(update_fields=["is_active"])
        self.unprofiled_user = get_user_model().objects.create_user(
            username="account-without-staff-profile", password="test"
        )
        self.practitioner = self.make_practitioner(self.local_staff, "NMC-LOCAL")
        self.surgery_practitioner = self.make_practitioner(self.surgery_staff, "NMC-SURGERY")
        self.foreign_practitioner = self.make_practitioner(self.foreign_staff, "NMC-FOREIGN")

        self.grant_view_permissions(self.admin_user, *IDENTITY_MODELS)
        self.unassigned = get_user_model().objects.create_user(
            username="identity-unassigned", password="test", is_staff=True
        )
        self.grant_view_permissions(self.unassigned, *IDENTITY_MODELS)

    @staticmethod
    def make_staff(username, staff_code, full_name, facility, department):
        user = get_user_model().objects.create_user(
            username=username, email=f"{username}@example.test", password="test"
        )
        staff = StaffProfile.objects.create(
            staff_code=staff_code, full_name=full_name, user=user,
            facility=facility, department=department, email=user.email,
        )
        return user, staff

    @staticmethod
    def make_practitioner(staff, registration_no):
        return PractitionerProfile.objects.create(
            staff=staff,
            council=PractitionerProfile.Council.NMC,
            registration_no=registration_no,
            specialty="General medicine",
        )

    @staticmethod
    def grant_view_permissions(user, *models):
        content_types = ContentType.objects.get_for_models(*models).values()
        permissions = Permission.objects.filter(
            content_type__in=content_types,
            codename__in=[f"view_{model._meta.model_name}" for model in models],
        )
        user.user_permissions.add(*permissions)

    def login(self, user=None):
        self.client.force_login(user or self.admin_user)
        return {"HTTP_X_FACILITY_CODE": "A01"}

    @staticmethod
    def url(model, view, pk=None):
        name = f"admin:{model._meta.app_label}_{model._meta.model_name}_{view}"
        return reverse(name, args=(pk,)) if pk is not None else reverse(name)

    def test_is_staff_and_django_view_permissions_without_hms_admin_grant_are_denied(self):
        self.client.force_login(self.unassigned)
        for model in IDENTITY_MODELS:
            with self.subTest(model=model.__name__):
                self.assertEqual(self.client.get(self.url(model, "changelist")).status_code, 403)

    def test_user_directory_is_facility_and_department_scoped(self):
        headers = self.login()
        response = self.client.get(self.url(get_user_model(), "changelist"), **headers)
        self.assertEqual(response.status_code, 200)
        visible_ids = set(response.context["cl"].result_list.values_list("pk", flat=True))
        self.assertEqual(visible_ids, {self.admin_user.pk, self.local_user.pk, self.inactive_user.pk})
        self.assertNotContains(response, self.foreign_user.username)
        self.assertNotContains(response, self.surgery_user.username)
        self.assertContains(response, self.inactive_user.username)
        self.assertNotContains(response, self.unprofiled_user.username)
        foreign_context = self.client.get(self.url(get_user_model(), "changelist") + "?facility=B02")
        self.assertEqual(foreign_context.status_code, 403)
        foreign_detail = self.client.get(self.url(get_user_model(), "change", self.foreign_user.pk), **headers)
        self.assertEqual(foreign_detail.status_code, 302)
        self.assertEqual(foreign_detail.url, reverse("admin:index"))

    def test_superuser_scope_uses_selected_facility_and_includes_all_its_departments(self):
        superuser = get_user_model().objects.create_superuser(
            username="identity-root", email="root@example.test", password="test"
        )
        headers = self.login(superuser)
        response = self.client.get(self.url(get_user_model(), "changelist"), **headers)
        self.assertEqual(response.status_code, 200)
        visible_ids = set(response.context["cl"].result_list.values_list("pk", flat=True))
        self.assertEqual(
            visible_ids,
            {self.admin_user.pk, self.local_user.pk, self.surgery_user.pk, self.inactive_user.pk},
        )
        self.assertNotIn(self.foreign_user.pk, visible_ids)
        # A system superuser without a staff profile has no facility-scoped
        # identity row and is intentionally absent from this facility directory.
        self.assertNotIn(superuser.pk, visible_ids)
        self.assertNotIn(self.unprofiled_user.pk, visible_ids)

    def test_facility_wide_admin_without_department_sees_each_department_in_facility(self):
        no_department_user = get_user_model().objects.create_user(
            username="facility-wide-admin", password="test", is_staff=True
        )
        StaffProfile.objects.create(
            staff_code="WIDE-ADMIN", full_name="Facility Wide Admin",
            user=no_department_user, facility=self.facility,
        )
        RoleAssignment.objects.create(
            user=no_department_user,
            group=Group.objects.get(name="Hospital administrator"),
            facility=self.facility,
            valid_from=timezone.localdate(),
        )
        self.grant_view_permissions(no_department_user, *IDENTITY_MODELS)
        self.client.force_login(no_department_user)
        response = self.client.get(
            self.url(get_user_model(), "changelist"), HTTP_X_FACILITY_CODE="A01"
        )
        self.assertEqual(response.status_code, 200)
        visible_ids = set(response.context["cl"].result_list.values_list("pk", flat=True))
        self.assertIn(self.local_user.pk, visible_ids)
        self.assertIn(self.surgery_user.pk, visible_ids)
        self.assertIn(self.inactive_user.pk, visible_ids)
        self.assertNotIn(self.foreign_user.pk, visible_ids)

    def test_user_password_and_privilege_fields_are_not_exposed_or_editable(self):
        headers = self.login()
        detail_url = self.url(get_user_model(), "change", self.local_user.pk)
        detail = self.client.get(detail_url, **headers)
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, 'name="password"')
        self.assertNotContains(detail, 'name="is_staff"')
        self.assertNotContains(detail, 'name="is_superuser"')
        self.assertNotContains(detail, 'name="groups"')
        self.assertNotContains(detail, self.local_user.password)
        self.assertEqual(self.client.get(self.url(get_user_model(), "add"), **headers).status_code, 403)
        self.assertEqual(
            self.client.post(detail_url, {
                "is_staff": "on", "is_superuser": "on", "is_active": "on",
                "password": "plaintext-must-not-apply", "_save": "Save",
            }, **headers).status_code,
            403,
        )
        self.assertEqual(self.client.post(self.url(get_user_model(), "delete", self.local_user.pk), {"post": "yes"}, **headers).status_code, 403)
        self.local_user.refresh_from_db()
        self.assertFalse(self.local_user.is_staff)
        self.assertFalse(self.local_user.is_superuser)

    def test_staff_profiles_are_facility_and_department_scoped_and_read_only(self):
        headers = self.login()
        url = self.url(StaffProfile, "changelist")
        response = self.client.get(url, **headers)
        self.assertEqual(response.status_code, 200)
        visible_ids = set(response.context["cl"].result_list.values_list("pk", flat=True))
        self.assertEqual(
            visible_ids,
            {self.admin_staff.pk, self.local_staff.pk, self.inactive_staff.pk},
        )
        detail_url = self.url(StaffProfile, "change", self.local_staff.pk)
        detail = self.client.get(detail_url, **headers)
        self.assertEqual(detail.status_code, 200)
        self.assertNotContains(detail, 'name="facility"')
        self.assertEqual(self.client.post(detail_url, {
            "facility": self.other_facility.pk,
            "department": self.other_department.pk,
            "user": self.admin_user.pk,
            "_save": "Save",
        }, **headers).status_code, 403)
        self.assertEqual(self.client.get(self.url(StaffProfile, "add"), **headers).status_code, 403)
        self.assertEqual(self.client.post(self.url(StaffProfile, "delete", self.local_staff.pk), {"post": "yes"}, **headers).status_code, 403)
        self.local_staff.refresh_from_db()
        self.assertEqual(self.local_staff.facility, self.facility)
        self.assertEqual(self.local_staff.department, self.department)

    def test_practitioner_profiles_are_scoped_and_cannot_be_reassigned_or_deleted(self):
        schedule_day = timezone.localdate() + timedelta(days=7)
        schedule = DoctorSchedule.objects.create(
            facility=self.facility,
            department=self.department,
            practitioner=self.practitioner,
            weekday=weekday_of(schedule_day),
            start_time=time(9),
            end_time=time(10),
            slot_minutes=30,
            valid_from=schedule_day,
        )
        headers = self.login()
        url = self.url(PractitionerProfile, "changelist")
        response = self.client.get(url, **headers)
        self.assertEqual(response.status_code, 200)
        visible_ids = set(response.context["cl"].result_list.values_list("pk", flat=True))
        self.assertEqual(visible_ids, {self.practitioner.pk})
        detail_url = self.url(PractitionerProfile, "change", self.practitioner.pk)
        self.assertEqual(self.client.get(detail_url, **headers).status_code, 200)
        self.assertEqual(self.client.post(detail_url, {
            "staff": self.foreign_staff.pk,
            "registration_no": "REASSIGNED",
            "_save": "Save",
        }, **headers).status_code, 403)
        self.assertEqual(self.client.get(self.url(PractitionerProfile, "delete", self.practitioner.pk), **headers).status_code, 403)
        self.assertTrue(DoctorSchedule.objects.filter(pk=schedule.pk).exists())
        self.assertEqual(self.client.get(self.url(PractitionerProfile, "change", self.foreign_practitioner.pk), **headers).url, reverse("admin:index"))

    def test_identity_admins_have_no_inline_selector_or_bulk_mutation_paths(self):
        from django.contrib import admin

        for model in IDENTITY_MODELS:
            model_admin = admin.site._registry[model]
            with self.subTest(model=model.__name__):
                self.assertIsNone(model_admin.actions)
                self.assertEqual(model_admin.get_inline_instances(None), [])
                self.assertEqual(model_admin.get_autocomplete_fields(None), ())
                self.assertEqual(model_admin.raw_id_fields, ())
                self.assertFalse(model_admin.has_add_permission(None))
                self.assertFalse(model_admin.has_change_permission(None))
                self.assertFalse(model_admin.has_delete_permission(None))

    def test_role_assignment_admin_respects_department_scope(self):
        scoped_user = get_user_model().objects.create_user(
            username="department-admin", password="test", is_staff=True,
        )
        StaffProfile.objects.create(
            staff_code="SCOPED-ADMIN", full_name="Department Admin", user=scoped_user,
            facility=self.facility, department=self.department,
        )
        RoleAssignment.objects.create(
            user=scoped_user, group=Group.objects.get(name="Hospital administrator"),
            facility=self.facility, department=self.department, valid_from=timezone.localdate(),
        )
        role = Group.objects.get(name="Doctor")
        local = RoleAssignment.objects.create(
            user=self.local_user, group=role, facility=self.facility,
            department=self.department, valid_from=timezone.localdate(),
        )
        other = RoleAssignment.objects.create(
            user=self.surgery_user, group=role, facility=self.facility,
            department=self.other_department, valid_from=timezone.localdate(),
        )
        self.grant_view_permissions(scoped_user, RoleAssignment)
        self.client.force_login(scoped_user)
        headers = {"HTTP_X_FACILITY_CODE": self.facility.code}
        listing = self.client.get(self.url(RoleAssignment, "changelist"), **headers)
        self.assertEqual(listing.status_code, 200)
        self.assertIn(local.pk, listing.context["cl"].result_list.values_list("pk", flat=True))
        self.assertNotIn(other.pk, listing.context["cl"].result_list.values_list("pk", flat=True))
        self.assertEqual(
            self.client.get(self.url(RoleAssignment, "change", other.pk), **headers).url,
            reverse("admin:index"),
        )
