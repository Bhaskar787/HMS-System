"""Dashboard aggregates reuse queue scope and never expose patient data."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility
from apps.core.modules import set_module_enabled
from apps.identity.models import RoleAssignment, StaffProfile
from apps.queue import services
from apps.queue.models import WalkInTicket
from apps.queue.tests import QueueTestBase


class QueueDashboardTests(QueueTestBase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate() + timedelta(days=2)
        self.session(self.day, (11, 0), (13, 0))
        services.issue_ticket(self.sita.pk, self.doctor.pk, self.facility, scope=self.issue_scope,
                              now=self.at(self.day - timedelta(days=1), 10))
        services.issue_ticket(self.ram.pk, self.doctor.pk, self.facility, scope=self.issue_scope,
                              now=self.at(self.day, 10))
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        self.client.force_authenticate(get_user_model().objects.get(pk=self.issue_scope.actor_id))
        self.url = "/api/v1/queue/dashboard-summary/"

    def test_counts_are_complete_scoped_and_private(self):
        response = self.client.get(self.url, {"date": self.day.isoformat()})
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["counts"]["total"], 2)
        self.assertEqual(response.data["counts"]["issued"], 1)
        self.assertEqual(response.data["counts"]["waiting"], 1)
        self.assertEqual(response.data["departments"][0]["counts"]["total"], 2)
        self.assertEqual(response.data["practitioners"][0]["id"], self.doctor.pk)
        self.assertNotIn(str(self.sita.pk), str(response.data))
        self.assertNotIn(self.sita.name, str(response.data))
        self.assertEqual(response["Cache-Control"], "private, no-store")
        empty = self.client.get(self.url, {"date": (self.day + timedelta(days=1)).isoformat()})
        self.assertEqual(empty.data["counts"]["total"], 0)

    def test_department_facility_and_module_denials(self):
        other = Department.objects.create(facility=self.facility, code="SURG", name="Surgery")
        user = get_user_model().objects.create_user(username="department-desk")
        StaffProfile.objects.create(user=user, staff_code="DEP-DESK", full_name="Desk", facility=self.facility, department=self.opd)
        RoleAssignment.objects.create(user=user, group=Group.objects.get(name="Front office"), facility=self.facility,
                                      department=self.opd, valid_from=timezone.localdate())
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get(self.url, {"date": self.day.isoformat(), "department": other.code}).status_code, 403)
        foreign = Facility.objects.create(code="B02", name="Other", group_code="B02")
        self.client.credentials(HTTP_X_FACILITY_CODE=foreign.code)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        set_module_enabled(self.facility, "queue", False)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_invalid_date_and_unauthorized_staff(self):
        self.assertEqual(self.client.get(self.url, {"date": "not-a-date"}).status_code, 400)
        user = get_user_model().objects.create_user(username="no-role", is_staff=True)
        self.client.force_authenticate(user)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_restricted_patients_excluded(self):
        self.sita.is_restricted = True
        self.sita.save(update_fields=["is_restricted"])
        response = self.client.get(self.url, {"date": self.day.isoformat()})
        self.assertEqual(response.data["counts"]["total"], 1)
        self.assertEqual(WalkInTicket.objects.count(), 2)
