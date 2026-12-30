"""desk actions (check in, cancel, print, day list)."""

import datetime as dt
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.queue.models import WalkInTicket
from apps.queue.services import QueueError, cancel, check_in, issue_ticket, next_walk_in_session, ticket_for_print
from apps.queue.tests import QueueTestBase, make_staff


class DeskActionServiceTests(QueueTestBase):
    """Fixed clock, as in step 2: "today" is tomorrow's date. Walk-in 11:00 to 13:00,
    15 minutes each, cut-off 30 minutes, so 6 tickets; the next one is 7 days later."""

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate() + dt.timedelta(days=1)
        self.next_week = self.today + dt.timedelta(days=7)
        self.session(self.today, (11, 0), (13, 0))

    def issue(self, patient=None, now=None):
        return issue_ticket((patient or self.sita).pk, self.doctor.pk, self.facility, scope=self.issue_scope,
                            now=now or self.at(self.today, 10))

    def future_ticket(self):
        ticket = self.issue(now=self.at(self.today, 12, 30))            # after cut-off: next week
        self.assertEqual((ticket.session_date, ticket.status), (self.next_week, "issued"))
        return ticket

    # --- check in ---

    def test_future_ticket_checks_in_on_its_day(self):
        ticket = check_in(self.future_ticket().pk, now=self.at(self.next_week, 10, 5))
        self.assertEqual(ticket.status, WalkInTicket.Status.WAITING)
        self.assertEqual(ticket.arrived_at, self.at(self.next_week, 10, 5))

    def test_cannot_check_in_before_the_day(self):
        ticket = self.future_ticket()
        with self.assertRaisesMessage(QueueError, "Check in on that day"):
            check_in(ticket.pk, now=self.at(self.today, 12, 45))

    def test_cannot_check_in_after_the_session_ends(self):
        ticket = self.future_ticket()
        with self.assertRaisesMessage(QueueError, "session is over"):
            check_in(ticket.pk, now=self.at(self.next_week, 13, 0))

    def test_same_day_ticket_is_already_checked_in(self):
        with self.assertRaisesMessage(QueueError, "already checked in"):
            check_in(self.issue().pk, now=self.at(self.today, 10, 1))

    def test_cancelled_ticket_cannot_check_in(self):
        ticket = self.future_ticket()
        cancel(ticket.pk, "Patient called to cancel")
        with self.assertRaisesMessage(QueueError, "'cancelled'"):
            check_in(ticket.pk, now=self.at(self.next_week, 10))

    # --- cancel ---

    def test_cancel_frees_the_place_and_keeps_the_reason(self):
        ticket = cancel(self.issue().pk, "Feeling better", now=self.at(self.today, 10, 2))
        self.assertEqual((ticket.status, ticket.cancel_reason), ("cancelled", "Feeling better"))
        self.assertEqual(ticket.cancelled_at, self.at(self.today, 10, 2))
        opening = next_walk_in_session(self.doctor.pk, self.facility.pk, now=self.at(self.today, 10, 3))
        self.assertEqual((opening.tickets_left, opening.next_token_number), (6, 2))

    def test_patient_can_get_a_new_ticket_after_cancelling(self):
        cancel(self.issue().pk, "Wrong doctor")
        self.assertEqual(self.issue().token, "W-002")

    def test_issued_future_ticket_can_be_cancelled(self):
        self.assertEqual(cancel(self.future_ticket().pk, "Travelling").status, "cancelled")

    def test_cannot_cancel_once_the_doctor_has_called(self):
        ticket = self.issue()
        for later in ("called", "in_consultation", "completed", "no_show", "cancelled"):
            WalkInTicket.objects.filter(pk=ticket.pk).update(status=later)
            with self.subTest(status=later), self.assertRaisesMessage(QueueError, "Cannot cancel"):
                cancel(ticket.pk, "Too late")

    # --- print ---

    def test_only_live_tickets_can_be_printed(self):
        ticket = self.issue()
        self.assertEqual(ticket_for_print(ticket), ticket)
        ticket = cancel(ticket.pk, "Left")
        with self.assertRaisesMessage(QueueError, "Cannot print"):
            ticket_for_print(ticket)


class DeskApiTests(QueueTestBase):
    """The desk endpoints with the real clock (the session is 3 days ahead);
    check-in success uses a patched clock set to that day."""

    def setUp(self):
        super().setUp()
        self.day = timezone.localdate() + dt.timedelta(days=3)
        self.session(self.day, (11, 0), (13, 0))
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.client.force_authenticate(make_staff("front", "Front office", self.facility))

    base = "/api/v1/queue/walk-in/tickets/"

    def issue(self, patient, **body):
        response = self.client.post(
            self.base, {"patient_id": str(patient.pk), "practitioner_id": self.doctor.pk, **body}, format="json",
        )
        self.assertEqual(response.status_code, 201, response.json())
        return response.json()

    def url(self, ticket, action=""):
        return f"{self.base}{ticket['id']}/" + (f"{action}/" if action else "")

    # --- day list ---

    def test_day_list_defaults_to_today_and_filters(self):
        first, second = self.issue(self.sita), self.issue(self.ram, priority_reason="elderly")
        self.assertEqual(self.client.get(self.base).json(), [])          # today: none (session is in 3 days)
        listed = self.client.get(self.base, {"date": self.day.isoformat()}).json()
        self.assertEqual([t["token"] for t in listed], ["W-001", "W-002"])
        by_patient = self.client.get(self.base, {"date": self.day.isoformat(), "patient_q": self.ram.uhid}).json()
        self.assertEqual([t["id"] for t in by_patient], [second["id"]])
        self.client.post(self.url(first, "cancel"), {"reason": "Left"}, format="json")
        waiting = self.client.get(self.base, {"date": self.day.isoformat(), "status": "issued"}).json()
        self.assertEqual([t["id"] for t in waiting], [second["id"]])

    def test_restricted_patients_tickets_are_hidden(self):
        ticket = self.issue(self.sita)
        self.sita.is_restricted = True
        self.sita.save()
        self.assertEqual(self.client.get(self.base, {"date": self.day.isoformat()}).json(), [])
        self.assertEqual(self.client.get(self.url(ticket)).status_code, 404)

    def test_bad_list_filter_is_400(self):
        self.assertEqual(self.client.get(self.base, {"date": "not-a-date"}).status_code, 400)

    # --- check in ---

    def test_check_in_on_the_day(self):
        ticket = self.issue(self.sita)
        early = self.client.post(self.url(ticket, "check-in"))
        self.assertEqual(early.status_code, 409)
        self.assertIn("Check in on that day", early.json()["detail"])
        on_the_day = dt.datetime.combine(self.day, dt.time(10, 30), tzinfo=timezone.get_current_timezone())
        with patch("django.utils.timezone.now", return_value=on_the_day):
            response = self.client.post(self.url(ticket, "check-in"))
        self.assertEqual(response.status_code, 200, response.json())
        self.assertEqual(response.json()["status"], "waiting")

    # --- cancel ---

    def test_cancel_needs_a_reason(self):
        ticket = self.issue(self.sita)
        self.assertEqual(self.client.post(self.url(ticket, "cancel"), {}, format="json").status_code, 400)
        response = self.client.post(self.url(ticket, "cancel"), {"reason": "Feeling better"}, format="json")
        self.assertEqual((response.status_code, response.json()["status"]), (200, "cancelled"))
        again = self.client.post(self.url(ticket, "cancel"), {"reason": "Twice"}, format="json")
        self.assertEqual(again.status_code, 409)

    # --- print ---

    def test_print_data_has_everything_the_ticket_shows(self):
        ticket = self.issue(self.sita, payment_reference="RCPT-9")
        response = self.client.get(self.url(ticket, "print"))
        self.assertEqual(response.status_code, 200, response.json())
        body = response.json()
        self.assertEqual(body["token"], "W-001")
        self.assertEqual((body["doctor_name"], body["room"]), ("Dr Sunita Sharma", "Room 3"))
        self.assertEqual((body["session_date"], body["session_time"], body["approx_time"]),
                         (self.day.isoformat(), "11:00 to 13:00", "11:00"))
        self.assertEqual((body["uhid"], body["fee_npr"]), (self.sita.uhid, "505.00"))
        self.assertEqual(body["payment"], "Paid at counter (receipt RCPT-9)")
        self.assertEqual(body["hospital"], "Main Hospital")
        self.assertEqual(body["public_code"], WalkInTicket.objects.get(pk=ticket["id"]).public_code)
        self.assertIn("check in", body["note"])

    def test_cancelled_ticket_cannot_be_printed(self):
        ticket = self.issue(self.sita)
        self.client.post(self.url(ticket, "cancel"), {"reason": "Left"}, format="json")
        self.assertEqual(self.client.get(self.url(ticket, "print")).status_code, 409)

    # --- who may do what ---

    def test_doctor_can_read_but_not_change(self):
        ticket = self.issue(self.sita)
        self.client.force_authenticate(make_staff("doctor", "Doctor", self.facility))
        self.assertEqual(self.client.get(self.url(ticket)).status_code, 200)
        self.assertEqual(self.client.get(self.url(ticket, "print")).status_code, 200)
        self.assertEqual(self.client.post(self.url(ticket, "check-in")).status_code, 403)
        self.assertEqual(self.client.post(self.url(ticket, "cancel"), {"reason": "x"}, format="json").status_code, 403)

    def test_other_facility_cannot_see_the_ticket(self):
        from apps.core.models import Facility

        ticket = self.issue(self.sita)
        Facility.objects.create(code="B01", name="Branch", group_code="B01")
        admin = get_user_model().objects.create_superuser(username="root", password="x", email="r@example.com")
        other = APIClient()
        other.force_authenticate(admin)
        other.credentials(HTTP_X_FACILITY_CODE="B01")
        self.assertEqual(other.get(self.url(ticket)).status_code, 403)
        self.assertEqual(other.post(self.url(ticket, "cancel"), {"reason": "x"}, format="json").status_code, 403)

    def test_actions_are_audited(self):
        ticket = self.issue(self.sita)
        self.client.post(self.url(ticket, "cancel"), {"reason": "Left"}, format="json")
        actions = set(SecurityAuditEvent.objects.filter(resource_type="walk_in_ticket").values_list("action", flat=True))
        self.assertEqual(actions, {"walk_in.issued", "walk_in.cancelled"})