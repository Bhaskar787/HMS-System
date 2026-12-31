from datetime import time

from django.contrib.auth.models import Group
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility, FacilityModule
from apps.identity.models import PractitionerProfile, RoleAssignment, RolePermission, StaffProfile, User
from apps.identity.rbac import sync_rbac
from apps.scheduling.models import DoctorSchedule, Slot


class ClinicalSetupApiTests(TestCase):
    def setUp(self):
        self.facility = Facility.objects.create(code="C03", name="City", group_code="A01")
        self.department = Department.objects.create(
            facility=self.facility, code="MED", name="Medicine", is_clinical=True,
        )
        sync_rbac()
        self.admin = self._user("admin", "IT administrator", "ADM-1", None)
        self.doctor = self._user("doctor", "Doctor", "DOC-1", self.department)
        self.client = APIClient()
        self.client.force_authenticate(self.admin)
        self.client.defaults["HTTP_X_FACILITY_CODE"] = self.facility.code

    def _user(self, username, role, staff_code, department):
        user = User.objects.create_user(username=username, password="test")
        StaffProfile.objects.create(
            staff_code=staff_code, user=user, full_name=f"{username.title()} Person",
            facility=self.facility, department=department, status=StaffProfile.Status.ACTIVE,
        )
        RoleAssignment.objects.create(
            user=user, group=Group.objects.get(name=role), facility=self.facility,
            department=department, valid_from=timezone.localdate(),
        )
        return user

    def test_doctor_role_staff_are_listed_as_needing_clinical_setup(self):
        response = self.client.get("/api/v1/clinical-setup/practitioners/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 1)
        self.assertEqual(response.data[0]["staff_code"], "DOC-1")
        self.assertEqual(response.data[0]["setup_state"], "registration_required")

    def test_doctor_role_can_receive_practitioner_registration(self):
        response = self.client.post("/api/v1/clinical-setup/practitioners/", {
            "staff_code": "DOC-1", "council": "NMC", "registration_no": "NMC-TEST-1",
            "specialty": "General medicine",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["setup_state"], "schedule_required")
        self.assertTrue(PractitionerProfile.objects.filter(staff__staff_code="DOC-1").exists())

    def test_role_assignment_alone_does_not_create_a_practitioner(self):
        self.assertFalse(PractitionerProfile.objects.filter(staff__user=self.doctor).exists())
        self.assertEqual(self.client.get("/api/v1/clinical-setup/practitioners/").data[0]["practitioner_id"], None)

    def test_schedule_setup_generates_future_slots_for_registered_doctor(self):
        PractitionerProfile.objects.create(
            staff=self.doctor.staff_profile, council="NMC", registration_no="NMC-TEST-2",
            specialty="General medicine",
        )
        response = self.client.post("/api/v1/clinical-setup/schedules/", {
            "staff_code": "DOC-1", "weekday": 1, "start_time": "09:00", "end_time": "10:00",
            "slot_minutes": 30, "valid_from": timezone.localdate().isoformat(),
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertGreater(response.data["slots_created"], 0)
        self.assertTrue(DoctorSchedule.objects.filter(practitioner__staff__staff_code="DOC-1").exists())
        self.assertGreater(Slot.objects.filter(schedule__practitioner__staff__staff_code="DOC-1").count(), 0)

    def test_schedule_requires_registration_first(self):
        response = self.client.post("/api/v1/clinical-setup/schedules/", {
            "staff_code": "DOC-1", "weekday": 1, "start_time": "09:00", "end_time": "10:00",
            "slot_minutes": 30,
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("staff_code", response.data)

    def test_doctor_can_view_only_their_own_setup(self):
        self._user("other-doctor", "Doctor", "DOC-2", self.department)
        self.client.force_authenticate(self.doctor)
        response = self.client.get("/api/v1/clinical-setup/practitioners/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["staff_code"] for row in response.data], ["DOC-1"])
        self.assertEqual(self.client.get("/api/v1/clinical-setup/schedules/").data, [])

    def test_doctor_self_setup_requires_dedicated_grant(self):
        RolePermission.objects.filter(
            group__name="Doctor", permission__code="appointments.manage_own_setup",
        ).delete()
        self.client.force_authenticate(self.doctor)
        denied = self.client.get("/api/v1/clinical-setup/practitioners/?scope=self")
        self.assertEqual(denied.status_code, 403)

    def test_doctor_can_read_only_own_sessions_without_setup_grant(self):
        other = self._user("other", "Doctor", "DOC-2", self.department)
        for index, user in enumerate((self.doctor, other), start=1):
            profile = PractitionerProfile.objects.create(
                staff=user.staff_profile, council="NMC", registration_no=f"REG-{index}",
            )
            DoctorSchedule.objects.create(
                facility=self.facility, department=self.department, practitioner=profile,
                weekday=1, start_time=time(9), end_time=time(10), slot_minutes=30,
                valid_from=timezone.localdate(),
            )
        RolePermission.objects.filter(group__name="Doctor", permission__code="appointments.manage_own_setup").delete()
        self.client.force_authenticate(self.doctor)
        url = "/api/v1/clinical-setup/my-sessions/"
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["staff_code"] for row in response.data], ["DOC-1"])
        self.assertEqual(self.client.post(url, {}, format="json").status_code, 405)
        self.assertEqual(self.client.get("/api/v1/clinical-setup/schedules/?scope=self").status_code, 403)
        self.assertEqual(self.client.post("/api/v1/clinical-setup/schedules/?scope=self", {}, format="json").status_code, 403)

    def test_my_sessions_requires_doctor_read_access_and_enabled_module(self):
        url = "/api/v1/clinical-setup/my-sessions/"
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_authenticate(self.doctor)
        RolePermission.objects.filter(group__name="Doctor", permission__code="appointments.read").delete()
        self.assertEqual(self.client.get(url).status_code, 403)
        sync_rbac()
        FacilityModule.objects.filter(facility=self.facility, module_id="appointments").update(is_enabled=False)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_clinical_write_does_not_control_self_setup(self):
        RolePermission.objects.filter(group__name="Doctor", permission__code="emr.write").delete()
        self.client.force_authenticate(self.doctor)
        response = self.client.get("/api/v1/clinical-setup/practitioners/?scope=self")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["staff_code"] for row in response.data], ["DOC-1"])

    def test_revoking_self_setup_blocks_schedule_writes(self):
        RolePermission.objects.filter(group__name="Doctor", permission__code="appointments.manage_own_setup").delete()
        self.client.force_authenticate(self.doctor)
        response = self.client.post("/api/v1/clinical-setup/schedules/?scope=self", {
            "weekday": 1, "start_time": "09:00", "end_time": "10:00", "slot_minutes": 30,
            "valid_from": timezone.localdate().isoformat(),
        }, format="json")
        self.assertEqual(response.status_code, 403)
        self.assertFalse(DoctorSchedule.objects.exists())

    def test_doctor_self_setup_requires_appointments_module_at_facility(self):
        FacilityModule.objects.filter(facility=self.facility, module_id="appointments").update(is_enabled=False)
        self.client.force_authenticate(self.doctor)
        denied = self.client.get("/api/v1/clinical-setup/practitioners/?scope=self")
        self.assertEqual(denied.status_code, 403)

    def test_facility_admin_keeps_facility_wide_doctor_setup(self):
        self._user("other-doctor", "Doctor", "DOC-2", self.department)
        response = self.client.get("/api/v1/clinical-setup/practitioners/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual({row["staff_code"] for row in response.data}, {"DOC-1", "DOC-2"})

    def test_admin_with_doctor_role_can_choose_own_scope(self):
        self.admin.staff_profile.department = self.department
        self.admin.staff_profile.save(update_fields=["department", "updated_at"])
        RoleAssignment.objects.create(
            user=self.admin, group=Group.objects.get(name="Doctor"), facility=self.facility,
            department=self.department, valid_from=timezone.localdate(),
        )
        self._user("other-doctor", "Doctor", "DOC-2", self.department)
        response = self.client.get("/api/v1/clinical-setup/practitioners/?scope=self")
        self.assertEqual(response.status_code, 200)
        self.assertEqual([row["staff_code"] for row in response.data], ["ADM-1"])

    def test_system_only_superuser_has_no_clinical_setup_authority(self):
        root = User.objects.create_superuser("root", "root@example.test", "test")
        self.client.force_authenticate(root)
        response = self.client.get("/api/v1/clinical-setup/practitioners/")
        self.assertEqual(response.status_code, 403)

    def test_doctor_can_create_their_own_practitioner_profile_without_staff_code(self):
        self.client.force_authenticate(self.doctor)
        response = self.client.post("/api/v1/clinical-setup/practitioners/", {
            "council": "NMC", "registration_no": "NMC-SELF-1", "specialty": "Medicine",
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["staff_code"], "DOC-1")
        self.assertTrue(PractitionerProfile.objects.filter(staff=self.doctor.staff_profile).exists())

    def test_doctor_cannot_set_up_another_staff_member(self):
        other = self._user("other-doctor", "Doctor", "DOC-2", self.department)
        self.client.force_authenticate(self.doctor)
        response = self.client.post("/api/v1/clinical-setup/practitioners/", {
            "staff_code": other.staff_profile.staff_code, "council": "NMC", "registration_no": "NMC-SELF-2",
        }, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertFalse(PractitionerProfile.objects.filter(staff=other.staff_profile).exists())

    def test_doctor_can_create_their_own_weekly_schedule(self):
        PractitionerProfile.objects.create(
            staff=self.doctor.staff_profile, council="NMC", registration_no="NMC-SELF-SCHEDULE",
        )
        self.client.force_authenticate(self.doctor)
        response = self.client.post("/api/v1/clinical-setup/schedules/", {
            "weekday": 1, "start_time": "09:00", "end_time": "10:00", "slot_minutes": 30,
            "valid_from": timezone.localdate().isoformat(),
        }, format="json")
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["staff_code"], "DOC-1")
        self.assertGreater(response.data["slots_created"], 0)

    def test_non_doctor_without_admin_access_cannot_manage_clinical_setup(self):
        nurse = self._user("nurse", "Nurse", "NUR-1", self.department)
        self.client.force_authenticate(nurse)
        self.assertEqual(self.client.get("/api/v1/clinical-setup/practitioners/").status_code, 403)


class PathologistRegistrationTests(TestCase):
    def setUp(self):
        self.facility = Facility.objects.create(code="P01", name="Test facility", group_code="P01")
        sync_rbac()
        self.admin = User.objects.create_user(username="path-admin")
        StaffProfile.objects.create(user=self.admin, staff_code="PA", full_name="Admin", facility=self.facility)
        RoleAssignment.objects.create(user=self.admin, group=Group.objects.get(name="IT administrator"),
                                      facility=self.facility, valid_from=timezone.localdate())
        self.pathologist = User.objects.create_user(username="path-test")
        self.staff = StaffProfile.objects.create(user=self.pathologist, staff_code="PP", full_name="Pathologist",
                                                 facility=self.facility)
        RoleAssignment.objects.create(user=self.pathologist, group=Group.objects.get(name="Pathologist"),
                                      facility=self.facility, valid_from=timezone.localdate())
        self.client = APIClient()
        self.client.defaults["HTTP_X_FACILITY_CODE"] = self.facility.code
        self.client.force_authenticate(self.admin)
        self.url = "/api/v1/clinical-setup/pathologists/PP/registration/"

    def test_admin_can_save_and_read_nmc_registration(self):
        response = self.client.post(self.url, {"council": "NMC", "registration_no": "TEST-P01"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.client.get(self.url).data["registration_no"], "TEST-P01")
        self.assertTrue(PractitionerProfile.objects.filter(staff=self.staff).exists())

    def test_pathologist_cannot_self_register_and_wrong_council_is_rejected(self):
        self.assertEqual(self.client.post(self.url, {"council": "NHPC", "registration_no": "TEST-P01"}, format="json").status_code, 400)
        self.client.force_authenticate(self.pathologist)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.post(self.url, {"council": "NMC", "registration_no": "TEST-P01"}, format="json").status_code, 403)

    def test_nurse_registration_requires_admin_and_nnc(self):
        nurse = User.objects.create_user(username="nurse-registration")
        staff = StaffProfile.objects.create(user=nurse, staff_code="NP", full_name="Nurse", facility=self.facility)
        RoleAssignment.objects.create(user=nurse, group=Group.objects.get(name="Nurse"),
                                      facility=self.facility, valid_from=timezone.localdate())
        url = "/api/v1/clinical-setup/nurses/NP/registration/"
        self.assertEqual(self.client.post(url, {"council": "NMC", "registration_no": "TEST-N"}, format="json").status_code, 400)
        response = self.client.post(url, {"council": "NNC", "registration_no": "TEST-N"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(self.client.get(url).data["council"], "NNC")
        self.assertTrue(PractitionerProfile.objects.filter(staff=staff, council="NNC").exists())
        self.client.force_authenticate(nurse)
        self.assertEqual(self.client.get(url).status_code, 403)

    def test_lab_technologist_registration_requires_nhpc_and_admin(self):
        from apps.core.models import Department
        department = Department.objects.create(facility=self.facility, code="LAB", name="Laboratory", is_clinical=True)
        user = User.objects.create_user(username="lab-registration")
        staff = StaffProfile.objects.create(user=user, staff_code="LP", full_name="Lab", facility=self.facility)
        RoleAssignment.objects.create(user=user, group=Group.objects.get(name="Lab technologist"),
                                      facility=self.facility, department=department, valid_from=timezone.localdate())
        url = "/api/v1/clinical-setup/professions/lab-technologists/LP/registration/"
        self.assertEqual(self.client.post(url, {"council": "NNC", "registration_no": "TEST-L"}, format="json").status_code, 400)
        response = self.client.post(url, {"council": "NHPC", "registration_no": "TEST-L"}, format="json")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(PractitionerProfile.objects.filter(staff=staff, council="NHPC").exists())
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(self.client.post(url, {"council": "NHPC", "registration_no": "TEST-L"}, format="json").status_code, 403)
