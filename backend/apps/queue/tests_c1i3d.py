"""Discovery uses workflow-specific records and explicit operational scope."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department
from apps.core.modules import set_module_enabled
from apps.identity.models import RoleAssignment, StaffProfile
from apps.queue.tests import QueueTestBase
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.services import generate_slots


class DiscoveryTests(QueueTestBase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate() + timedelta(days=2)
        self.walk = self.session(self.day, (11, 0), (13, 0))
        self.other = Department.objects.create(facility=self.facility, code="SURG", name="Surgery")
        self.other_doctor = self.make_doctor("DOC-2", "Other synthetic doctor", "NMC-2", self.facility, self.other)
        self.app_schedule = DoctorSchedule.objects.create(facility=self.facility, department=self.other,
            practitioner=self.other_doctor, weekday=(self.day.weekday()+1) % 7, start_time="09:00",
            end_time="10:00", slot_minutes=15, valid_from=timezone.localdate(), session_type="appointment")
        self.wide = self.user("wide", "Front office")
        self.wide.staff_profile.department = self.opd
        self.wide.staff_profile.save()
        self.narrow = self.user("narrow", "Front office", self.opd)
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        self.client.force_authenticate(self.wide)

    def user(self, name, role, department=None):
        user = get_user_model().objects.create_user(username=name)
        StaffProfile.objects.create(user=user, staff_code=name, full_name=name, facility=self.facility,
                                    department=department)
        RoleAssignment.objects.create(user=user, group=Group.objects.get(name=role), facility=self.facility,
                                      department=department, valid_from=timezone.localdate())
        return user

    def discovery(self):
        return self.client.get("/api/v1/queue/walk-in/discovery/")

    def test_walk_in_discovery_ignores_appointment_slots(self):
        result = self.discovery()
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual([r["id"] for r in result.data["practitioners"]], [self.doctor.pk])
        self.assertEqual([r["id"] for r in result.data["departments"]], [self.opd.pk])
        DoctorSchedule.objects.filter(pk=self.app_schedule.pk).update(session_type="walk_in")
        result = self.discovery()
        self.assertEqual({r["id"] for r in result.data["practitioners"]}, {self.doctor.pk, self.other_doctor.pk})
        self.walk.is_active = False
        self.walk.save(update_fields=["is_active"])
        self.assertEqual([r["id"] for r in self.discovery().data["practitioners"]], [self.other_doctor.pk])

    def test_facility_role_home_does_not_limit_and_department_role_does(self):
        DoctorSchedule.objects.filter(pk=self.app_schedule.pk).update(session_type="walk_in")
        self.assertEqual(len(self.discovery().data["departments"]), 2)
        self.client.force_authenticate(self.narrow)
        self.assertEqual([r["id"] for r in self.discovery().data["departments"]], [self.opd.pk])
        response = self.client.get("/api/v1/queue/walk-in/next-session/", {
            "practitioner_id": self.other_doctor.pk, "department_id": self.other.pk})
        self.assertEqual(response.status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code, HTTP_X_DEPARTMENT_CODE="UNKNOWN")
        self.assertEqual(self.discovery().status_code, 403)

    def test_history_filters_do_not_require_future_slots(self):
        generate_slots(self.day, self.day)
        slot = Slot.objects.filter(schedule=self.app_schedule).first()
        Appointment.objects.create(patient=self.sita, slot=slot, practitioner=self.other_doctor,
            appointment_date=self.day, status=Appointment.Status.COMPLETED)
        Slot.objects.filter(schedule=self.app_schedule).update(is_blocked=True)
        DoctorSchedule.objects.filter(pk=self.app_schedule.pk).update(is_active=False)
        Department.objects.filter(pk=self.other.pk).update(is_active=False)
        result = self.client.get("/api/v1/scheduling/appointments/filter-options/")
        self.assertEqual(result.status_code, 200, result.data)
        self.assertEqual([r["id"] for r in result.data["departments"]], [self.other.pk])
        self.assertEqual([r["id"] for r in result.data["practitioners"]], [self.other_doctor.pk])
        self.client.force_authenticate(self.narrow)
        self.assertEqual(self.client.get("/api/v1/scheduling/appointments/filter-options/").data["departments"], [])

    def test_disabled_queue_and_missing_explicit_grant(self):
        set_module_enabled(self.facility, "queue", False)
        self.assertEqual(self.discovery().status_code, 403)
        set_module_enabled(self.facility, "queue", True)
        admin = self.user("admin", "Hospital administrator")
        self.client.force_authenticate(admin)
        self.assertEqual(self.discovery().status_code, 200)
        self.assertEqual(self.client.post("/api/v1/queue/walk-in/tickets/", {}).status_code, 403)
