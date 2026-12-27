"""Transactional queue audit regression tests."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Barrier
from unittest.mock import patch

from django.db import close_old_connections, connections
from django.test import TransactionTestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.queue import services
from apps.queue.models import DisplayBoard, WalkInTicket
from apps.queue.tests import QueueTestBase, make_staff
from apps.queue.tests_helpers import doctor_scope


class QueueAuditTests(QueueTestBase):
    def setUp(self):
        super().setUp()
        self.day = timezone.localdate() + timedelta(days=1)
        self.session(self.day, (11, 0), (13, 0))
        self.now = self.at(self.day, 10)

    def issue(self, **kwargs):
        return services.issue_ticket(self.sita.pk, self.doctor.pk, self.facility,
                                     scope=self.issue_scope, now=self.now, **kwargs)

    def events(self, action):
        return SecurityAuditEvent.objects.filter(action=action)

    def test_complete_transition_history_and_redaction(self):
        ticket = self.issue()
        scope = doctor_scope(self.doctor.pk)
        services.call_next(self.doctor.pk, self.facility, now=self.now, scope=scope)
        services.send_back(ticket.pk, self.doctor.pk, scope=scope)
        services.call_next(self.doctor.pk, self.facility, now=self.now, scope=scope)
        services.start_consultation(ticket.pk, self.doctor.pk, now=self.now, scope=scope)
        services.complete(ticket.pk, self.doctor.pk, now=self.now, scope=scope)
        actions = ["issued", "called", "sent_back", "called", "consultation_started", "completed"]
        rows = list(SecurityAuditEvent.objects.filter(resource_id=str(ticket.pk),
                    resource_type="walk_in_ticket").order_by("pk"))
        self.assertEqual([r.action for r in rows], ["walk_in." + a for a in actions])
        self.assertEqual(rows[-1].metadata["previous_status"], "in_consultation")
        self.assertEqual(rows[-1].metadata["status"], "completed")
        self.assertEqual(rows[-1].facility_id, self.facility.pk)
        for row in rows:
            self.assertIsNone(row.remote_addr)
            self.assertEqual(set(row.metadata) - {"department_id", "source", "status", "previous_status"}, set())
            self.assertNotIn(ticket.public_code, str(row.metadata))

    def test_check_in_cancel_and_rejected_retry(self):
        services.issue_ticket(self.sita.pk, self.doctor.pk, self.facility, scope=self.issue_scope,
                              now=self.at(self.day - timedelta(days=1), 10))
        ticket = WalkInTicket.objects.get(patient=self.sita)
        services.check_in(ticket.pk, now=self.now)
        with self.assertRaises(services.QueueError):
            services.check_in(ticket.pk, now=self.now)
        services.cancel(ticket.pk, "test reason", now=self.now)
        self.assertEqual(self.events("walk_in.checked_in").count(), 1)
        self.assertEqual(self.events("walk_in.cancelled").count(), 1)

    def test_audit_failure_rolls_back_issue_and_transition(self):
        with patch("apps.queue.services.record_security_event", side_effect=RuntimeError("audit unavailable")):
            with self.assertRaises(RuntimeError):
                self.issue()
        self.assertFalse(WalkInTicket.objects.exists())
        ticket = self.issue()
        with patch("apps.queue.services.record_security_event", side_effect=RuntimeError("audit unavailable")):
            with self.assertRaises(RuntimeError):
                services.cancel(ticket.pk, "reason", now=self.now)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "waiting")
        self.assertFalse(self.events("walk_in.cancelled").exists())

    def test_outer_rollback_removes_success_event(self):
        from django.db import transaction
        with self.assertRaises(RuntimeError), transaction.atomic():
            self.issue()
            raise RuntimeError()
        self.assertFalse(WalkInTicket.objects.exists())
        self.assertFalse(self.events("walk_in.issued").exists())

    def test_no_show_repeat_safe_and_failure_atomic(self):
        ticket = self.issue()
        later = self.now + timedelta(days=2)
        with patch("apps.queue.services.record_security_event", side_effect=RuntimeError()):
            with self.assertRaises(RuntimeError):
                services.mark_walk_in_no_shows(later)
        ticket.refresh_from_db()
        self.assertEqual(ticket.status, "waiting")
        self.assertEqual(services.mark_walk_in_no_shows(later), 1)
        self.assertEqual(services.mark_walk_in_no_shows(later), 0)
        row = self.events("walk_in.no_show").get()
        self.assertIsNone(row.actor_id)
        self.assertEqual(row.metadata["source"], "system")

    def test_board_mutations_and_audit_failure(self):
        admin = make_staff("board-admin", "Hospital administrator", self.facility)
        client = APIClient()
        client.force_authenticate(admin)
        url = "/api/v1/queue/boards/"
        body = {"name": "Hall", "department_code": self.opd.code, "is_active": True}
        with patch("apps.queue.services.record_security_event", side_effect=RuntimeError()):
            with self.assertRaises(RuntimeError):
                client.post(url, body, format="json")
        self.assertFalse(DisplayBoard.objects.exists())
        response = client.post(url, body, format="json")
        self.assertEqual(response.status_code, 201)
        board = DisplayBoard.objects.get()
        old_code = board.code
        detail = f"{url}{board.pk}/"
        for payload in ({"name": "Hall 2"}, {"is_active": False}, {"is_active": True}):
            self.assertEqual(client.patch(detail, payload, format="json").status_code, 200)
        self.assertEqual(client.post(detail + "new-code/").status_code, 200)
        board.refresh_from_db()
        self.assertNotEqual(old_code, board.code)
        for action in ("created", "updated", "deactivated", "activated", "link_rotated"):
            row = self.events("queue.board." + action).get()
            self.assertEqual(row.actor_id, admin.pk)
            self.assertNotIn(old_code, str(row.metadata))
            self.assertNotIn(board.code, str(row.metadata))

    def test_denial_and_workspace_visibility(self):
        user = make_staff("no-board", "Front office", self.facility)
        client = APIClient()
        client.force_authenticate(user)
        self.assertEqual(client.post("/api/v1/queue/boards/", {}).status_code, 403)
        self.assertTrue(self.events("queue.authorization.denied").filter(actor=user).exists())
        ticket = self.issue()
        admin = make_staff("audit-admin", "Hospital administrator", self.facility)
        client.force_authenticate(admin)
        response = client.get("/api/v1/rbac/workspace/security-events/", {"module": "walk_in"})
        self.assertEqual(response.status_code, 200)
        row = next(r for r in response.json()["results"] if r["action"] == "walk_in.issued")
        self.assertEqual(row["metadata"]["status"], "waiting")
        self.assertNotIn(ticket.public_code, str(row))
        client.force_authenticate(user)
        self.assertEqual(client.get("/api/v1/rbac/workspace/security-events/").status_code, 403)


class QueueAuditConcurrencyTests(TransactionTestCase):
    make_doctor = QueueTestBase.make_doctor
    make_patient = QueueTestBase.make_patient
    session = QueueTestBase.session
    at = staticmethod(QueueTestBase.at)

    def setUp(self):
        QueueTestBase.setUp(self)
        self.day = timezone.localdate() + timedelta(days=1)
        self.session(self.day, (11, 0), (13, 0))
        self.ticket = services.issue_ticket(self.sita.pk, self.doctor.pk, self.facility,
                                           scope=self.issue_scope, now=self.at(self.day, 10))

    def test_concurrent_cancel_has_one_success_event(self):
        barrier = Barrier(2, timeout=20)

        def cancel():
            close_old_connections()
            try:
                barrier.wait()
                services.cancel(self.ticket.pk, "test", now=self.at(self.day, 10))
                return True
            except services.QueueError:
                return False
            finally:
                connections.close_all()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(lambda _: cancel(), range(2))), [True, False])
        self.assertEqual(SecurityAuditEvent.objects.filter(action="walk_in.cancelled").count(), 1)
