"""Public queue integration and privacy regression tests."""
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Facility
from apps.queue.services import ticket_status
from apps.queue.models import DisplayBoard
from apps.queue.services import board_data, new_board_code
from apps.queue.tests_doctor import DoctorQueueBase
from apps.queue.tests import QueueTestBase
from apps.scheduling.models import DoctorSchedule


class PublicTicketIntegrationTests(DoctorQueueBase):
    def test_future_waiting_record_has_no_live_estimate(self):
        info = ticket_status(self.w1, now=self.now() - timedelta(days=1))
        self.assertIsNone(info["people_ahead"])
        self.assertIsNone(info["estimated_wait_minutes"])
        self.assertIsNone(info["now_serving"])

    def test_other_facility_cannot_affect_public_queue_position(self):
        other = Facility.objects.create(code="B02", name="Other", group_code="B02")
        self.w3.facility = other
        self.w3.status = "called"
        self.w3.called_at = self.now()
        self.w3.save(update_fields=["facility", "status", "called_at"])
        info = ticket_status(self.w1, now=self.now())
        self.assertIsNone(info["now_serving"])
        self.assertEqual(info["people_ahead"], 0)

    def test_public_query_parameters_do_not_change_ticket(self):
        response = APIClient().get(f"/api/v1/queue/ticket/{self.w1.public_code}/",
                                   {"facility": "B02", "patient": self.ram.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["token"], self.w1.token)
        self.assertFalse({"patient_id", "patient_name", "uhid", "id"} & set(response.data))

    def test_board_rejects_inconsistent_facility_and_excludes_foreign_tickets(self):
        other = Facility.objects.create(code="B02", name="Other", group_code="B02")
        board = DisplayBoard.objects.create(facility=self.facility, department=self.opd,
                                            name="Test", code=new_board_code())
        self.w3.facility = other
        self.w3.status = "called"
        self.w3.save(update_fields=["facility", "status"])
        self.assertTrue(all(row["now_serving"] is None for row in board_data(board, self.now())["doctors"]))
        board.facility = other
        board.save(update_fields=["facility"])
        self.assertEqual(APIClient().get(f"/api/v1/queue/board/{board.code}/").status_code, 404)


class PublicDiscoveryRegressionTests(QueueTestBase):
    def test_multiple_weekdays_return_one_practitioner_per_department(self):
        day = timezone.localdate() + timedelta(days=2)
        schedule = self.session(day, (11, 0), (13, 0))
        DoctorSchedule.objects.create(
            facility=self.facility, department=self.opd, practitioner=self.doctor,
            weekday=(schedule.weekday + 1) % 7, start_time="11:00", end_time="13:00",
            slot_minutes=15, valid_from=schedule.valid_from, session_type="walk_in",
        )
        client = APIClient()
        client.force_authenticate(get_user_model().objects.get(pk=self.issue_scope.actor_id))
        client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        result = client.get("/api/v1/queue/walk-in/discovery/")
        self.assertEqual([row["id"] for row in result.data["practitioners"]], [self.doctor.pk])
