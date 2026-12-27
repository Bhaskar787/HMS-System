"""The waiting-hall board (public data, board management)."""

import datetime as dt
from unittest.mock import patch

from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department
from apps.core.modules import set_module_enabled
from apps.queue.models import DisplayBoard, WalkInTicket
from apps.queue.services import _pick_room, issue_ticket, new_board_code
from apps.queue.tests_helpers import call_next
from apps.queue.tests import QueueTestBase, make_staff
from apps.scheduling import services as scheduling
from apps.scheduling.models import Appointment, DoctorSchedule, Slot
from apps.scheduling.tests_helpers import admin_scope

APPOINTMENT = DoctorSchedule.SessionType.APPOINTMENT


class BoardTestBase(QueueTestBase):
    """Session day is tomorrow; the clock is fixed at 11:30 on that day.
    Dr Sunita: walk-in 11:00 to 13:00 in Room 3. Sita W-001, Ram W-002 and Hari W-003
    (elderly) arrived at 10:00; the doctor called W-003 first (priority), so W-001 and
    W-002 are next.
    Dr Bikash: appointments 09:00 to 12:00 in Room 5; the 11:00 patient is with him,
    the 11:15 patient has arrived."""

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate() + dt.timedelta(days=1)
        self.session(self.today, (11, 0), (13, 0))
        self.bikash = self.make_doctor("DOC-2", "Dr Bikash Adhikari", "NMC-Q-2", self.facility, self.opd)
        appointments = self.session(self.today, (9, 0), (12, 0), kind=APPOINTMENT, doctor=self.bikash)
        DoctorSchedule.objects.filter(pk=appointments.pk).update(room="Room 5")
        self.hari, self.gita, self.mina = (self.make_patient(n) for n in
                                           ("Hari Example Rai", "Gita Example Rai", "Mina Example Rai"))
        for patient, extra in ((self.sita, {}), (self.ram, {}), (self.hari, {"priority_reason": "elderly"})):
            issue_ticket(patient.pk, self.doctor.pk, self.facility, scope=self.issue_scope, now=self.at(self.today, 10), **extra)
        scheduling.generate_slots(self.today, self.today)
        slots = Slot.objects.filter(practitioner=self.bikash)
        scope = admin_scope(self.facility.pk)
        with_doctor = scheduling.book(self.gita.pk, slots.get(start_at=self.at(self.today, 11)).pk, scope=scope)
        arrived = scheduling.book(self.mina.pk, slots.get(start_at=self.at(self.today, 11, 15)).pk, scope=scope)
        # Only the statuses matter here (check-in has its own time window in scheduling).
        Appointment.objects.filter(pk=with_doctor.pk).update(status=Appointment.Status.IN_CONSULTATION)
        Appointment.objects.filter(pk=arrived.pk).update(status=Appointment.Status.CHECKED_IN)

        clock = patch("django.utils.timezone.now", return_value=self.at(self.today, 11, 30))
        clock.start()
        self.addCleanup(clock.stop)
        self.first_call = call_next(self.doctor.pk, self.facility)          # W-003 (priority)
        self.board = DisplayBoard.objects.create(
            facility=self.facility, department=self.opd, name="OPD hall", code=new_board_code(),
        )


class PublicBoardTests(BoardTestBase):
    def get(self, code=None):
        return APIClient().get(f"/api/v1/queue/board/{code or self.board.code}/")

    def rows(self):
        response = self.get()
        self.assertEqual(response.status_code, 200, response.content)
        return {row["doctor_name"]: row for row in response.json()["doctors"]}

    def test_each_doctor_row(self):
        rows = self.rows()
        self.assertEqual(list(rows), ["Dr Bikash Adhikari", "Dr Sunita Sharma"])     # by name
        sunita = rows["Dr Sunita Sharma"]
        self.assertEqual(sunita["now_serving"], {"label": "W-003", "kind": "walk_in"})
        self.assertEqual((sunita["next_walk_in"], sunita["walk_in_waiting"]), (["W-001", "W-002"], 2))
        self.assertEqual(sunita["room"], "Room 3")
        bikash = rows["Dr Bikash Adhikari"]
        self.assertEqual(bikash["now_serving"], {"label": "A 11:00", "kind": "appointment"})
        self.assertEqual((bikash["appointments_waiting"], bikash["room"]), (1, "Room 5"))

    def test_header_and_no_caching(self):
        response = self.get()
        body = response.json()
        self.assertEqual((body["board"], body["department"], body["facility"]),
                         ("OPD hall", "General Medicine", "Main Hospital"))
        self.assertEqual(body["refresh_seconds"], 10)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_no_patient_names_or_uhids_anywhere(self):
        content = self.get().content.decode()
        for patient in (self.sita, self.ram, self.hari, self.gita, self.mina):
            self.assertNotIn(patient.name, content)
            self.assertNotIn(patient.uhid, content)
            self.assertNotIn(str(patient.pk), content)

    def test_finished_and_cancelled_tokens_leave_the_board(self):
        WalkInTicket.objects.filter(token_number=1).update(status="cancelled")
        self.assertEqual(self.rows()["Dr Sunita Sharma"]["next_walk_in"], ["W-002"])

    def test_doctor_without_a_session_today_is_not_shown(self):
        self.make_doctor("DOC-3", "Dr Off Today", "NMC-Q-3", self.facility, self.opd)
        self.assertNotIn("Dr Off Today", self.rows())

    def test_other_departments_stay_off_this_board(self):
        ent = Department.objects.create(facility=self.facility, code="ENT", name="ENT")
        DisplayBoard.objects.filter(pk=self.board.pk).update(department=ent)
        self.assertEqual(self.get().json()["doctors"], [])

    def test_wrong_or_switched_off_board_is_404(self):
        self.assertEqual(self.get("not-a-real-code").status_code, 404)
        DisplayBoard.objects.filter(pk=self.board.pk).update(is_active=False)
        self.assertEqual(self.get().status_code, 404)

    def test_queue_module_off_hides_the_board(self):
        set_module_enabled(self.facility, "queue", False)
        self.assertEqual(self.get().status_code, 404)

    def test_room_is_the_running_session_else_the_next_else_the_last(self):
        at = lambda h: self.at(self.today, h)  # noqa: E731
        sessions = [{"start": at(9), "end": at(11), "room": "R1"}, {"start": at(14), "end": at(16), "room": "R2"}]
        self.assertEqual(_pick_room(sessions, at(10)), "R1")
        self.assertEqual(_pick_room(sessions, at(12)), "R2")
        self.assertEqual(_pick_room(sessions, at(17)), "R2")


class BoardManagementTests(BoardTestBase):
    base = "/api/v1/queue/boards/"

    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.client.force_authenticate(make_staff("hadmin", "Hospital administrator", self.facility))

    def test_administrator_creates_a_board(self):
        response = self.client.post(self.base, {"name": "OPD first floor", "department_code": "MED"}, format="json")
        self.assertEqual(response.status_code, 201, response.json())
        body = response.json()
        self.assertEqual((body["department_name"], body["is_active"]), ("General Medicine", True))
        self.assertEqual(len(body["code"]), 24)
        self.assertEqual(body["board_path"], f"/api/v1/queue/board/{body['code']}/")
        self.assertEqual(APIClient().get(body["board_path"]).status_code, 200)

    def test_bad_department_or_duplicate_name_is_refused(self):
        bad = self.client.post(self.base, {"name": "X", "department_code": "NOPE"}, format="json")
        self.assertEqual(bad.status_code, 400)
        dup = self.client.post(self.base, {"name": "OPD hall", "department_code": "MED"}, format="json")
        self.assertEqual(dup.status_code, 400)

    def test_new_code_kills_the_old_link(self):
        old = self.board.code
        response = self.client.post(f"{self.base}{self.board.pk}/new-code/")
        self.assertEqual(response.status_code, 200)
        self.assertNotEqual(response.json()["code"], old)
        self.assertEqual(APIClient().get(f"/api/v1/queue/board/{old}/").status_code, 404)

    def test_rename_and_switch_off(self):
        response = self.client.patch(f"{self.base}{self.board.pk}/", {"name": "Main hall", "is_active": False},
                                     format="json")
        self.assertEqual((response.status_code, response.json()["name"]), (200, "Main hall"))
        self.board.refresh_from_db()
        self.assertFalse(self.board.is_active)

    def test_list_and_front_office_refused(self):
        self.assertEqual([b["name"] for b in self.client.get(self.base).json()], ["OPD hall"])
        self.client.force_authenticate(make_staff("front", "Front office", self.facility))
        self.assertEqual(self.client.get(self.base).status_code, 403)
        self.assertEqual(self.client.post(self.base, {"name": "X", "department_code": "MED"}).status_code, 403)