"""The nightly no-show job."""

import datetime as dt
from io import StringIO
from unittest.mock import patch

from django.core.management import call_command

from apps.queue.models import WalkInTicket
from apps.queue.services import mark_walk_in_no_shows
from apps.queue.tests_doctor import DoctorQueueBase


class NightlyNoShowTests(DoctorQueueBase):
    """Session day "today" (tomorrow's date); W-001, W-002, W-003 all arrived."""

    def set_status(self, ticket, value):
        WalkInTicket.objects.filter(pk=ticket.pk).update(status=value)

    def statuses(self):
        return dict(WalkInTicket.objects.values_list("token_number", "status"))

    def test_unseen_tickets_become_no_show_the_next_day(self):
        self.set_status(self.w2, "called")
        self.set_status(self.w3, "issued")
        count = mark_walk_in_no_shows(now=self.at(self.today + dt.timedelta(days=1), 0, 30))
        self.assertEqual(count, 3)
        self.assertEqual(self.statuses(), {1: "no_show", 2: "no_show", 3: "no_show"})

    def test_nothing_changes_on_the_session_day_itself(self):
        self.assertEqual(mark_walk_in_no_shows(now=self.at(self.today, 23, 59)), 0)
        self.assertEqual(set(self.statuses().values()), {"waiting"})

    def test_finished_cancelled_and_in_consultation_are_left_alone(self):
        self.set_status(self.w1, "completed")
        self.set_status(self.w2, "cancelled")
        self.set_status(self.w3, "in_consultation")
        self.assertEqual(mark_walk_in_no_shows(now=self.at(self.today + dt.timedelta(days=1), 1)), 0)
        self.assertEqual(self.statuses(), {1: "completed", 2: "cancelled", 3: "in_consultation"})

    def test_management_command(self):
        out = StringIO()
        with patch("django.utils.timezone.now", return_value=self.at(self.today + dt.timedelta(days=1), 0, 30)):
            call_command("mark_walk_in_no_shows", stdout=out)
        self.assertIn("Marked 3 walk-in tickets as no-show.", out.getvalue())

class HmsJobRunnerTests(NightlyNoShowTests):
    """The walk-in job also runs through the shared job runner (hms_job), with its lock."""

    def test_runs_through_hms_job(self):
        out = StringIO()
        with patch("django.utils.timezone.now", return_value=self.at(self.today + dt.timedelta(days=1), 0, 30)):
            call_command("hms_job", "mark_walk_in_no_shows", stdout=out)
        self.assertIn("mark_walk_in_no_shows success", out.getvalue())
        self.assertEqual(set(self.statuses().values()), {"no_show"})
