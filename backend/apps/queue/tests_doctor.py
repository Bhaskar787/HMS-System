"""Step 4 of walk-in tickets: the doctor's queue (call next, start, complete, send back)."""

import datetime as dt
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.identity.models import RoleAssignment
from apps.queue.models import WalkInTicket
from apps.queue.services import (
    QueueError,
    issue_ticket,
)
from apps.queue.tests import QueueTestBase, make_staff
from apps.queue.tests_helpers import call_next, complete, doctor_queue, send_back, start_consultation


class DoctorQueueBase(QueueTestBase):
    """Session day is tomorrow, walk-in 11:00 to 13:00. Three patients arrive at 10:00:
    Sita W-001, Ram W-002, Hari W-003 (elderly, so priority)."""

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate() + dt.timedelta(days=1)
        self.session(self.today, (11, 0), (13, 0))
        self.hari = self.make_patient("Hari Example Rai")
        self.w1 = self.issue(self.sita)
        self.w2 = self.issue(self.ram)
        self.w3 = self.issue(self.hari, priority_reason="elderly")

    def issue(self, patient, **extra):
        return issue_ticket(patient.pk, self.doctor.pk, self.facility, scope=self.issue_scope, now=self.at(self.today, 10), **extra)

    def now(self, hour=11, minute=0):
        return self.at(self.today, hour, minute)

    def call(self):
        return call_next(self.doctor.pk, self.facility, now=self.now())

    def see(self, ticket):
        """Start and complete the consultation of a called ticket."""
        start_consultation(ticket.pk, self.doctor.pk)
        return complete(ticket.pk, self.doctor.pk)


class DoctorQueueServiceTests(DoctorQueueBase):
    def test_priority_first_then_token_order(self):
        order = []
        for _ in range(3):
            ticket = self.call()
            order.append(ticket.token)
            self.see(ticket)
        self.assertEqual(order, ["W-003", "W-001", "W-002"])

    def test_call_sets_status_and_time(self):
        ticket = self.call()
        self.assertEqual((ticket.status, ticket.called_at), ("called", self.now()))

    def test_only_one_patient_with_the_doctor_at_a_time(self):
        self.call()
        with self.assertRaisesMessage(QueueError, "W-003 is still called"):
            self.call()
        start_consultation(self.w3.pk, self.doctor.pk)
        with self.assertRaisesMessage(QueueError, "still in consultation"):
            self.call()

    def test_full_visit_records_the_times(self):
        ticket = self.call()
        started = start_consultation(ticket.pk, self.doctor.pk, now=self.now(11, 2))
        done = complete(ticket.pk, self.doctor.pk, now=self.now(11, 14))
        self.assertEqual(started.consultation_started_at, self.now(11, 2))
        self.assertEqual((done.status, done.completed_at), ("completed", self.now(11, 14)))

    def test_sent_back_patient_goes_behind_the_others(self):
        hari = self.call()                                      # W-003 (priority) not in the room
        send_back(hari.pk, self.doctor.pk)
        hari.refresh_from_db()
        self.assertEqual((hari.status, hari.recall_count), ("waiting", 1))
        order = []
        for _ in range(3):
            ticket = self.call()
            order.append(ticket.token)
            self.see(ticket)
        self.assertEqual(order, ["W-001", "W-002", "W-003"])

    def test_patients_who_have_not_arrived_are_not_called(self):
        WalkInTicket.objects.all().update(status=WalkInTicket.Status.ISSUED)
        with self.assertRaisesMessage(QueueError, "No one is waiting"):
            self.call()

    def test_cancelled_tickets_are_skipped(self):
        WalkInTicket.objects.filter(pk=self.w3.pk).update(status=WalkInTicket.Status.CANCELLED)
        self.assertEqual(self.call().token, "W-001")

    def test_wrong_order_of_steps_is_refused(self):
        with self.assertRaisesMessage(QueueError, "Cannot start"):
            start_consultation(self.w1.pk, self.doctor.pk)          # waiting, not called
        ticket = self.call()
        with self.assertRaisesMessage(QueueError, "Cannot complete"):
            complete(ticket.pk, self.doctor.pk)                     # called, not started
        start_consultation(ticket.pk, self.doctor.pk)
        with self.assertRaisesMessage(QueueError, "Only a called ticket"):
            send_back(ticket.pk, self.doctor.pk)                    # already in the room

    def test_another_doctors_ticket_is_refused(self):
        other = self.make_doctor("DOC-2", "Dr Bikash Adhikari", "NMC-Q-2", self.facility, self.opd)
        with self.assertRaisesMessage(QueueError, "another doctor's queue"):
            start_consultation(self.w1.pk, other.pk)

    def test_queue_screen_data(self):
        WalkInTicket.objects.filter(pk=self.w2.pk).update(status=WalkInTicket.Status.ISSUED)
        self.call()                                                 # W-003
        queue = doctor_queue(self.doctor.pk, self.facility, now=self.now())
        self.assertEqual(queue["now_serving"].token, "W-003")
        self.assertEqual([t.token for t in queue["waiting"]], ["W-001"])
        self.assertEqual((queue["counts"]["issued"], queue["counts"]["called"]), (1, 1))

    def test_other_days_are_not_in_todays_queue(self):
        queue = doctor_queue(self.doctor.pk, self.facility, now=self.at(self.today + dt.timedelta(days=1), 11))
        self.assertEqual((queue["now_serving"], queue["waiting"]), (None, []))


class DoctorQueueApiTests(DoctorQueueBase):
    """The clock is fixed at 11:00 on the session day for these tests."""

    def setUp(self):
        super().setUp()
        clock = patch("django.utils.timezone.now", return_value=self.now())
        clock.start()
        self.addCleanup(clock.stop)
        self.doctor_user = self.link_user(self.doctor, "dr.sunita")
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.client.force_authenticate(self.doctor_user)

    def link_user(self, practitioner, username):
        """Give a practitioner a login with the Doctor role at the facility."""
        user = get_user_model().objects.create_user(username=username, password="x")
        practitioner.staff.user = user
        practitioner.staff.save(update_fields=["user"])
        RoleAssignment.objects.create(
            user=user, group=Group.objects.get(name="Doctor"), facility=self.facility,
            valid_from=timezone.localdate() - dt.timedelta(days=1),
        )
        return user

    base = "/api/v1/queue/doctor/"

    def act(self, ticket_id, action_name):
        return self.client.post(f"{self.base}tickets/{ticket_id}/{action_name}/")

    def test_today_shows_the_queue_in_calling_order(self):
        response = self.client.get(f"{self.base}today/")
        self.assertEqual(response.status_code, 200, response.json())
        body = response.json()
        self.assertEqual(body["doctor_name"], "Dr Sunita Sharma")
        self.assertIsNone(body["now_serving"])
        self.assertEqual([t["token"] for t in body["waiting"]], ["W-003", "W-001", "W-002"])
        self.assertEqual(body["waiting"][0]["priority"], "Elderly")

    def test_call_start_complete(self):
        called = self.client.post(f"{self.base}call-next/")
        self.assertEqual((called.status_code, called.json()["token"]), (200, "W-003"))
        self.assertEqual(self.client.post(f"{self.base}call-next/").status_code, 409)
        ticket_id = called.json()["id"]
        self.assertEqual(self.act(ticket_id, "start").json()["status"], "in_consultation")
        self.assertEqual(self.act(ticket_id, "complete").json()["status"], "completed")
        today = self.client.get(f"{self.base}today/").json()
        self.assertEqual((today["completed"], len(today["waiting"])), (1, 2))

    def test_send_back(self):
        ticket_id = self.client.post(f"{self.base}call-next/").json()["id"]
        response = self.act(ticket_id, "send-back")
        self.assertEqual((response.json()["status"], response.json()["recall_count"]), ("waiting", 1))

    def test_unknown_action_and_wrong_step(self):
        self.assertEqual(self.act(self.w1.pk, "dance").status_code, 404)
        self.assertEqual(self.act(self.w1.pk, "complete").status_code, 409)

    def test_another_doctor_cannot_touch_my_queue(self):
        other = self.make_doctor("DOC-2", "Dr Bikash Adhikari", "NMC-Q-2", self.facility, self.opd)
        self.client.force_authenticate(self.link_user(other, "dr.bikash"))
        self.assertEqual(self.client.get(f"{self.base}today/").json()["waiting"], [])
        self.assertEqual(self.client.post(f"{self.base}call-next/").status_code, 409)   # nobody waiting for him
        self.assertEqual(self.act(self.w1.pk, "send-back").status_code, 404)

    def test_front_office_has_no_doctor_queue(self):
        self.client.force_authenticate(make_staff("front", "Front office", self.facility))
        self.assertEqual(self.client.get(f"{self.base}today/").status_code, 403)
        self.assertEqual(self.client.post(f"{self.base}call-next/").status_code, 403)

    def test_doctor_role_without_practitioner_profile(self):
        self.client.force_authenticate(make_staff("nurse.doc", "Doctor", self.facility))
        response = self.client.get(f"{self.base}today/")
        self.assertEqual(response.status_code, 403)
        self.assertIn("practitioner profile", response.json()["detail"])

    def test_actions_are_audited(self):
        ticket_id = self.client.post(f"{self.base}call-next/").json()["id"]
        self.act(ticket_id, "start")
        actions = set(SecurityAuditEvent.objects.filter(resource_type="walk_in_ticket", resource_id=str(ticket_id)).values_list("action", flat=True))
        self.assertEqual(actions, {"walk_in.issued", "walk_in.called", "walk_in.consultation_started"})