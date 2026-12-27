import datetime as dt

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.core.models import Department, Facility
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient
from apps.patients.services import register_patient
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.services import generate_slots, weekday_of
from apps.scheduling.tests_helpers import activate_doctor


class SchedulingAdminSecurityTests(TestCase):
    """Admin is a facility-scoped, read-only diagnostic surface."""

    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main", group_code="A01")
        self.other_facility = Facility.objects.create(code="B02", name="Branch", group_code="B02")
        self.department = Department.objects.create(
            facility=self.facility, code="MED", name="Medicine"
        )
        self.other_department = Department.objects.create(
            facility=self.other_facility, code="MED", name="Medicine"
        )
        sync_rbac()

        self.reader = self._staff_user("reader", "Front office", self.facility, self.department)
        self.doctor = self._staff_user("doctor-reader", "Doctor", self.facility, self.department)
        self.unassigned = get_user_model().objects.create_user(
            username="unassigned-admin", password="test", is_staff=True
        )
        self._grant_model_view_permissions(self.reader)
        self._grant_model_view_permissions(self.doctor)
        self._grant_model_view_permissions(self.unassigned)

        self.practitioner = self._practitioner(
            "DOC-1", "Dr Main", self.facility, self.department, self.doctor
        )
        self.other_practitioner = self._practitioner(
            "DOC-2", "Dr Branch", self.other_facility, self.other_department
        )
        self.day = timezone.localdate() + dt.timedelta(days=7)
        self.schedule = self._schedule(self.practitioner, self.facility, self.department)
        self.other_schedule = self._schedule(
            self.other_practitioner, self.other_facility, self.other_department
        )
        generate_slots(self.day, self.day)
        self.main_slots = list(Slot.objects.filter(facility=self.facility).order_by("start_at"))
        self.branch_slots = list(Slot.objects.filter(facility=self.other_facility).order_by("start_at"))
        self.visible_patient = self._patient("Visible patient")
        self.restricted_patient = self._patient("Restricted patient")
        Patient.objects.filter(pk=self.restricted_patient.pk).update(is_restricted=True)
        self.restricted_patient.refresh_from_db()
        self.merged_survivor = self._patient("Surviving patient")
        self.merged_patient = self._patient("Merged patient")
        Patient.objects.filter(pk=self.merged_patient.pk).update(
            status=Patient.Status.MERGED, merged_into=self.merged_survivor
        )
        self.merged_patient.refresh_from_db()

        self.visible_appointment = self._appointment(self.visible_patient, self.main_slots[0])
        self.foreign_appointment = self._appointment(self._patient("Branch patient", self.other_facility), self.branch_slots[0])
        self.restricted_appointment = self._appointment(self.restricted_patient, self.main_slots[1])
        self.merged_appointment = self._appointment(self.merged_patient, self.main_slots[2])

    def _staff_user(self, username, role, facility, department):
        user = get_user_model().objects.create_user(
            username=username, password="test", is_staff=True
        )
        profile = StaffProfile.objects.create(
            staff_code=username.upper(), full_name=username, user=user,
            facility=facility, department=department,
        )
        RoleAssignment.objects.create(
            user=user, group=Group.objects.get(name=role), facility=facility,
            department=department, valid_from=timezone.localdate(),
        )
        return user

    def _grant_model_view_permissions(self, user):
        for model in (DoctorSchedule, Slot, Appointment):
            permission = Permission.objects.get(
                content_type__app_label="scheduling", codename=f"view_{model._meta.model_name}"
            )
            user.user_permissions.add(permission)

    def _practitioner(self, code, name, facility, department, user=None):
        if user is not None:
            staff = user.staff_profile
            staff.full_name = name
            staff.department = department
            staff.save(update_fields=["full_name", "department"])
        else:
            staff = StaffProfile.objects.create(
                staff_code=code, full_name=name, facility=facility,
                department=department,
            )
        activate_doctor(staff)
        return PractitionerProfile.objects.create(
            staff=staff, council=PractitionerProfile.Council.NMC,
            registration_no=f"NMC-{code}",
        )

    def _schedule(self, practitioner, facility, department):
        return DoctorSchedule.objects.create(
            facility=facility, department=department, practitioner=practitioner,
            weekday=weekday_of(self.day), start_time=dt.time(9), end_time=dt.time(12),
            slot_minutes=10, valid_from=self.day,
        )

    def _patient(self, name, facility=None):
        return register_patient(
            facility=facility or self.facility,
            data={"name": name, "sex": Patient.Sex.FEMALE, "dob": dt.date(1990, 1, 1)},
            registered_by=None,
        )

    def _appointment(self, patient, slot):
        return Appointment.objects.create(
            patient=patient, slot=slot, practitioner=slot.practitioner,
            appointment_date=timezone.localtime(slot.start_at).date(),
        )

    def _login(self, user, facility_code="A01"):
        self.client.force_login(user)
        return {"HTTP_X_FACILITY_CODE": facility_code}

    def _url(self, model, view, pk=None):
        opts = model._meta
        name = f"admin:{opts.app_label}_{opts.model_name}_{view}"
        return reverse(name, args=(pk,)) if pk is not None else reverse(name)

    def test_is_staff_and_model_view_permissions_without_hms_role_are_denied(self):
        headers = self._login(self.unassigned)
        for model in (DoctorSchedule, Slot, Appointment):
            with self.subTest(model=model.__name__):
                response = self.client.get(self._url(model, "changelist"), **headers)
                self.assertEqual(response.status_code, 403)

    def test_authorized_reader_sees_only_selected_facility_schedules_and_slots(self):
        headers = self._login(self.reader)
        schedule_list = self.client.get(self._url(DoctorSchedule, "changelist"), **headers)
        slot_list = self.client.get(self._url(Slot, "changelist"), **headers)
        self.assertEqual(schedule_list.status_code, 200)
        self.assertEqual(slot_list.status_code, 200)
        self.assertEqual(
            list(schedule_list.context["cl"].result_list.values_list("pk", flat=True)),
            [self.schedule.pk],
        )
        self.assertEqual(
            set(slot_list.context["cl"].result_list.values_list("pk", flat=True)),
            {slot.pk for slot in self.main_slots},
        )
        foreign_query = self.client.get(
            self._url(DoctorSchedule, "changelist") + "?facility=B02"
        )
        self.assertEqual(foreign_query.status_code, 403)

    def test_appointment_admin_hides_foreign_restricted_and_merged_records(self):
        headers = self._login(self.reader)
        response = self.client.get(self._url(Appointment, "changelist"), **headers)
        self.assertEqual(response.status_code, 200)
        visible_ids = set(response.context["cl"].result_list.values_list("pk", flat=True))
        self.assertIn(self.visible_appointment.pk, visible_ids)
        self.assertNotContains(response, self.visible_patient.name)
        for private_appointment in (
            self.foreign_appointment, self.restricted_appointment, self.merged_appointment
        ):
            with self.subTest(appointment=private_appointment.pk):
                self.assertNotIn(private_appointment.pk, visible_ids)
                detail = self.client.get(
                    self._url(Appointment, "change", private_appointment.pk), **headers
                )
                self.assertEqual(detail.status_code, 302)
                self.assertEqual(detail.url, reverse("admin:index"))

    def test_doctor_sees_only_own_appointments(self):
        other_main_practitioner = self._practitioner(
            "DOC-3", "Dr Other Main", self.facility,
            Department.objects.create(facility=self.facility, code="SURG", name="Surgery"),
        )
        other_schedule = self._schedule(other_main_practitioner, self.facility, other_main_practitioner.staff.department)
        generate_slots(self.day, self.day)
        other_slot = Slot.objects.filter(schedule=other_schedule).first()
        other_appointment = self._appointment(self._patient("Other doctor patient"), other_slot)
        headers = self._login(self.doctor)
        response = self.client.get(self._url(Appointment, "changelist"), **headers)
        self.assertEqual(response.status_code, 200)
        visible_ids = set(response.context["cl"].result_list.values_list("pk", flat=True))
        self.assertIn(self.visible_appointment.pk, visible_ids)
        self.assertNotIn(other_appointment.pk, visible_ids)

    def test_admin_detail_is_read_only_and_direct_mutations_are_rejected(self):
        headers = self._login(self.reader)
        for model, obj in (
            (DoctorSchedule, self.schedule), (Slot, self.main_slots[0]),
            (Appointment, self.visible_appointment),
        ):
            with self.subTest(model=model.__name__):
                detail_url = self._url(model, "change", obj.pk)
                detail = self.client.get(detail_url, **headers)
                self.assertEqual(detail.status_code, 200)
                self.assertNotContains(detail, 'name="_save"')
                self.assertEqual(self.client.post(detail_url, {"_save": "Save"}, **headers).status_code, 403)
                add_url = self._url(model, "add")
                delete_url = self._url(model, "delete", obj.pk)
                self.assertEqual(self.client.get(add_url, **headers).status_code, 403)
                self.assertEqual(self.client.post(add_url, {"_save": "Save"}, **headers).status_code, 403)
                self.assertEqual(self.client.get(delete_url, **headers).status_code, 403)
                self.assertEqual(self.client.post(delete_url, {"post": "yes"}, **headers).status_code, 403)

    def test_unsafe_bulk_delete_is_unavailable_and_does_not_mutate(self):
        headers = self._login(self.reader)
        url = self._url(Appointment, "changelist")
        listing = self.client.get(url, **headers)
        self.assertEqual(listing.status_code, 200)
        self.assertNotContains(listing, 'name="action"')
        response = self.client.post(url, {
            "action": "delete_selected", "_selected_action": [self.visible_appointment.pk],
            "index": 0,
        }, **headers)
        self.assertTrue(Appointment.objects.filter(pk=self.visible_appointment.pk).exists())

    def test_superuser_still_does_not_see_restricted_or_merged_patient_appointments(self):
        superuser = get_user_model().objects.create_superuser(
            username="scheduling-superuser", password="test", email="admin@example.com"
        )
        headers = self._login(superuser)
        response = self.client.get(self._url(Appointment, "changelist"), **headers)
        self.assertEqual(response.status_code, 200)
        visible_ids = set(response.context["cl"].result_list.values_list("pk", flat=True))
        self.assertIn(self.visible_appointment.pk, visible_ids)
        self.assertNotIn(self.restricted_appointment.pk, visible_ids)
        self.assertNotIn(self.merged_appointment.pk, visible_ids)

    def test_no_inline_or_foreign_key_selector_can_create_or_reassign_scheduling_data(self):
        from django.contrib import admin

        for model in (DoctorSchedule, Slot, Appointment):
            model_admin = admin.site._registry[model]
            with self.subTest(model=model.__name__):
                self.assertEqual(model_admin.get_inline_instances(None), [])
                self.assertEqual(model_admin.get_autocomplete_fields(None), ())
                self.assertEqual(model_admin.raw_id_fields, ())
                self.assertFalse(model_admin.has_add_permission(None))
                self.assertFalse(model_admin.has_change_permission(None))
                self.assertFalse(model_admin.has_delete_permission(None))
                self.assertEqual(
                    set(model_admin.get_readonly_fields(None)),
                    {field.name for field in model._meta.fields},
                )

