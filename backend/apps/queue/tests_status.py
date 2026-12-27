""" Test cases for the patient's ticket status page (QR on the slip)."""

import datetime as dt
from unittest.mock import patch

from rest_framework.test import APIClient

from apps.core.modules import set_module_enabled
from apps.queue.models import WalkInTicket
from apps.queue.services import cancel, issue_ticket, ticket_status
from apps.queue.tests_helpers import call_next, start_consultation
from apps.queue.tests_doctor import DoctorQueueBase


class TicketStatusTests(DoctorQueueBase):
    """Walk-in 11:00 to 13:00, 15 minutes each. Arrived at 10:00: Sita W-001,
    Ram W-002, Hari W-003 (elderly, so he is called first)."""

    def status_at(self, ticket, hour, minute=0):
        ticket.refresh_from_db()
        return ticket_status(ticket, now=self.now(hour, minute))

    def get(self, ticket, hour=11, minute=0):
        with patch("django.utils.timezone.now", return_value=self.now(hour, minute)):
            return APIClient().get(f"/api/v1/queue/ticket/{ticket.public_code}/")

    # --- place in line and wait ---

    def test_before_the_session_the_wait_counts_from_the_start(self):
        sita = self.status_at(self.w1, 10, 30)
        self.assertEqual((sita["people_ahead"], sita["now_serving"]), (1, None))      # Hari is ahead
        self.assertEqual(sita["estimated_wait_minutes"], 30 + 15)                    # 30 min to 11:00, then Hari

    def test_during_the_session_the_patient_with_the_doctor_counts(self):
        call_next(self.doctor.pk, self.facility, now=self.now(11))                   # W-003
        sita, ram = self.status_at(self.w1, 11, 5), self.status_at(self.w2, 11, 5)
        self.assertEqual(sita["now_serving"], "W-003")
        self.assertEqual((sita["people_ahead"], sita["estimated_wait_minutes"]), (0, 15))
        self.assertEqual((ram["people_ahead"], ram["estimated_wait_minutes"]), (1, 30))

    def test_called_and_with_the_doctor(self):
        hari = call_next(self.doctor.pk, self.facility, now=self.now(11))
        called = self.status_at(hari, 11, 1)
        self.assertIn("called", called["status_text"])
        self.assertIsNone(called["people_ahead"])
        start_consultation(hari.pk, self.doctor.pk)
        self.assertEqual(self.status_at(hari, 11, 2)["status_text"], "You are with the doctor.")

    def test_future_ticket_asks_to_check_in(self):
        later = issue_ticket(self.make_patient("Gita Example Rai").pk, self.doctor.pk, self.facility, scope=self.issue_scope,
                             now=self.now(12, 45))                                     # after cut-off
        info = self.status_at(later, 12, 46)
        self.assertEqual(later.status, "issued")
        self.assertIn("check in", info["status_text"])
        self.assertIsNone(info["estimated_wait_minutes"])

    def test_cancelled_ticket_says_so(self):
        cancel(self.w2.pk, "Left")
        self.assertEqual(self.status_at(self.w2, 11)["status_text"], "This ticket was cancelled.")

    # --- the public endpoint ---

    def test_public_page_needs_no_login(self):
        response = self.get(self.w1, 10, 30)
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual((body["token"], body["status"], body["room"]), ("W-001", "waiting", "Room 3"))
        self.assertEqual((body["doctor_name"], body["session_time"]), ("Dr Sunita Sharma", "11:00 to 13:00"))
        self.assertEqual((body["people_ahead"], body["estimated_wait_minutes"]), (1, 45))
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_no_patient_details_on_the_page(self):
        response = self.get(self.w1)
        content = response.content.decode()
        for value in (self.sita.name, self.sita.uhid, str(self.sita.pk)):
            self.assertNotIn(value, content)
        self.assertFalse({"id", "patient_id", "uhid", "patient_name", "public_code"} & set(response.json()))

    def test_wrong_code_or_module_off_is_404(self):
        self.assertEqual(APIClient().get("/api/v1/queue/ticket/not-a-code/").status_code, 404)
        set_module_enabled(self.facility, "queue", False)
        self.assertEqual(self.get(self.w1).status_code, 404)

    def test_each_code_shows_only_its_own_ticket(self):
        self.assertEqual(self.get(self.w2).json()["token"], "W-002")
        self.assertEqual(WalkInTicket.objects.filter(public_code=self.w2.public_code).count(), 1)