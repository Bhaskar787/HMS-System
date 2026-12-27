"""Tests for walk-in tickets: issuing tokens."""

import datetime as dt
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import Department, Facility
from apps.core.modules import set_module_enabled
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.identity.rbac import sync_rbac
from apps.patients.models import Patient
from apps.patients.services import register_patient
from apps.queue.authorization import QueueScope
from apps.queue.models import WalkInTicket
from apps.queue.services import QueueError, issue_ticket, next_walk_in_session
from apps.scheduling.models import DoctorSchedule, Slot
from apps.scheduling.services import BookingError, book, generate_slots, weekday_of
from apps.scheduling.tests_helpers import activate_doctor, admin_scope

WALK_IN = DoctorSchedule.SessionType.WALK_IN


def make_staff(username, role, facility):
    user = get_user_model().objects.create_user(username=username, password="x")
    StaffProfile.objects.create(staff_code=username.upper(), full_name=username, user=user, facility=facility)
    RoleAssignment.objects.create(
        user=user, group=Group.objects.get(name=role), facility=facility, valid_from=timezone.localdate(),
    )
    return user


class QueueTestBase(TestCase):
    def setUp(self):
        sync_rbac()
        self.facility = Facility.objects.create(code="A01", name="Main Hospital", group_code="A01")
        self.opd = Department.objects.create(facility=self.facility, code="MED", name="General Medicine")
        self.doctor = self.make_doctor("DOC-1", "Dr Sunita Sharma", "NMC-Q-1", self.facility, self.opd)
        issuer = make_staff("queue-issuer", "Front office", self.facility)
        self.issue_scope = QueueScope(issuer.pk, self.facility.pk, None, "queue.write")
        self.sita = self.make_patient("Sita Example Rai")
        self.ram = self.make_patient("Ram Example Rai")

    def make_doctor(self, code, name, reg_no, facility, department):
        staff = StaffProfile.objects.create(
            staff_code=code, full_name=name, facility=facility, department=department, designation="Doctor",
        )
        activate_doctor(staff)        # slots are only generated for an active doctor with a login and Doctor role
        return PractitionerProfile.objects.create(
            staff=staff, council=PractitionerProfile.Council.NMC, registration_no=reg_no,
        )

    def make_patient(self, name, facility=None):
        return register_patient(
            facility=facility or self.facility,
            data={"name": name, "sex": Patient.Sex.FEMALE, "dob": date(1990, 2, 3)}, registered_by=None,
        )

    def session(self, day, start, end, kind=WALK_IN, minutes=15, cutoff=30, doctor=None, **extra):
        return DoctorSchedule.objects.create(
            facility=self.facility, department=self.opd, practitioner=doctor or self.doctor,
            weekday=weekday_of(day), start_time=dt.time(*start), end_time=dt.time(*end),
            slot_minutes=minutes, valid_from=timezone.localdate(), session_type=kind,
            walk_in_cutoff_minutes=cutoff, room="Room 3", **extra,
        )

    @staticmethod
    def at(day, hour, minute=0):
        return dt.datetime.combine(day, dt.time(hour, minute), tzinfo=timezone.get_current_timezone())


class IssueTicketTests(QueueTestBase):
    """The service, with a fixed clock: "today" is tomorrow's date, so nothing depends on
    the real time of day. Walk-in 11:00 to 13:00, 15 min each, cut-off 30 -> 6 tickets."""

    def setUp(self):
        super().setUp()
        self.today = timezone.localdate() + dt.timedelta(days=1)
        self.walk_in = self.session(self.today, (11, 0), (13, 0))

    def issue(self, patient=None, now=None, **extra):
        return issue_ticket(
            (patient or self.sita).pk, self.doctor.pk, self.facility,
            scope=self.issue_scope, now=now or self.at(self.today, 10), **extra,
        )

    # --- the ticket itself ---

    def test_same_day_ticket_is_waiting_at_once(self):
        ticket = self.issue()
        self.assertEqual(ticket.token, "W-001")
        self.assertEqual(ticket.status, WalkInTicket.Status.WAITING)       # decision 11
        self.assertIsNotNone(ticket.arrived_at)
        self.assertEqual(ticket.session_date, self.today)
        self.assertEqual(ticket.approx_time, self.at(self.today, 11))
        self.assertEqual(ticket.room, "Room 3")
        self.assertEqual(ticket.fee_npr, Decimal("505.00"))                # decision 14
        self.assertEqual(len(ticket.public_code), 12)

    def test_tokens_count_up_and_time_moves_by_minutes_per_patient(self):
        self.issue(self.sita)
        second = self.issue(self.ram)
        self.assertEqual(second.token, "W-002")
        self.assertEqual(second.approx_time, self.at(self.today, 11, 15))

    def test_approx_time_is_never_in_the_past(self):
        self.issue(self.sita)                                               # would be 11:00
        late = self.issue(self.ram, now=self.at(self.today, 11, 40))        # 11:15 is gone
        self.assertEqual(late.approx_time, self.at(self.today, 11, 41))

    def test_priority_reason_is_kept(self):
        self.assertEqual(self.issue(priority_reason="elderly").priority_reason, "elderly")

    def test_unknown_priority_reason_is_refused(self):
        with self.assertRaisesMessage(QueueError, "priority"):
            self.issue(priority_reason="vip")

    def test_payment_reference_and_issuer_are_kept(self):
        desk = make_staff("front", "Front office", self.facility)
        ticket = issue_ticket(self.sita.pk, self.doctor.pk, self.facility,
            scope=QueueScope(desk.pk, self.facility.pk, None, "queue.write"),
            now=self.at(self.today, 10), payment_reference="RCPT-77")
        self.assertEqual(ticket.payment_reference, "RCPT-77")
        self.assertEqual(ticket.created_by, desk)

    # --- which session ---

    def test_after_cut_off_ticket_goes_to_next_walk_in_day(self):
        ticket = self.issue(now=self.at(self.today, 12, 30))                # 13:00 - 30 min
        self.assertEqual(ticket.session_date, self.today + dt.timedelta(days=7))
        self.assertEqual(ticket.status, WalkInTicket.Status.ISSUED)         # must check in later
        self.assertIsNone(ticket.arrived_at)
        self.assertEqual(ticket.token, "W-001")

    def test_full_session_sends_the_next_patient_to_the_next_session(self):
        for n in range(6):
            self.issue(self.make_patient(f"Patient Number {n}"))
        seventh = self.issue()
        self.assertEqual(seventh.session_date, self.today + dt.timedelta(days=7))

    def test_later_session_the_same_day_is_used_first(self):
        afternoon = self.session(self.today, (14, 0), (15, 0), minutes=20, cutoff=0)
        ticket = self.issue(now=self.at(self.today, 12, 45))
        self.assertEqual((ticket.schedule, ticket.session_date), (afternoon, self.today))
        self.assertEqual(ticket.approx_time, self.at(self.today, 14))

    def test_no_session_within_7_days_is_refused(self):
        self.walk_in.valid_to = self.today
        self.walk_in.save()
        with self.assertRaisesMessage(QueueError, "no walk-in session"):
            self.issue(now=self.at(self.today, 12, 30))

    def test_appointment_sessions_never_take_tickets(self):
        self.walk_in.delete()
        self.session(self.today, (9, 0), (11, 0), kind=DoctorSchedule.SessionType.APPOINTMENT)
        self.assertIsNone(next_walk_in_session(self.doctor.pk, self.facility.pk, now=self.at(self.today, 8)))

    def test_doctor_at_another_facility_is_not_found(self):
        other = Facility.objects.create(code="B01", name="Branch", group_code="A01")
        self.assertIsNone(next_walk_in_session(self.doctor.pk, other.pk, now=self.at(self.today, 10)))

    def test_doctor_on_leave_gets_no_tickets(self):
        self.doctor.staff.status = StaffProfile.Status.ON_LEAVE
        self.doctor.staff.save()
        self.assertIsNone(next_walk_in_session(self.doctor.pk, self.facility.pk, now=self.at(self.today, 10)))

    def test_cancelled_ticket_frees_a_place_but_its_number_is_not_reused(self):
        first = self.issue(self.sita)
        first.status = WalkInTicket.Status.CANCELLED
        first.save()
        opening = next_walk_in_session(self.doctor.pk, self.facility.pk, now=self.at(self.today, 10))
        self.assertEqual((opening.tickets_left, opening.next_token_number), (6, 2))
        self.assertEqual(self.issue(self.ram).token, "W-002")

    # --- one place per patient, per doctor, per day ---

    def test_same_patient_cannot_get_two_tickets_for_the_same_day(self):
        self.issue()
        with self.assertRaisesMessage(QueueError, "already has a walk-in ticket"):
            self.issue()

    def test_patient_with_an_appointment_that_day_gets_no_ticket(self):
        self.session(self.today, (9, 0), (11, 0), kind=DoctorSchedule.SessionType.APPOINTMENT)
        generate_slots(self.today, self.today)
        book(self.sita.pk, Slot.objects.order_by("start_at").first().pk, scope=admin_scope(self.facility.pk))
        with self.assertRaisesMessage(QueueError, "already has an appointment"):
            self.issue()

    def test_patient_with_a_ticket_cannot_book_an_appointment_that_day(self):
        self.session(self.today, (9, 0), (11, 0), kind=DoctorSchedule.SessionType.APPOINTMENT)
        generate_slots(self.today, self.today)
        self.issue()
        with self.assertRaisesMessage(BookingError, "walk-in ticket"):
            book(self.sita.pk, Slot.objects.order_by("start_at").first().pk, scope=admin_scope(self.facility.pk))

    # --- which patients ---

    def test_deceased_patient_is_refused(self):
        self.sita.status = Patient.Status.DECEASED
        self.sita.save()
        with self.assertRaisesMessage(QueueError, "deceased"):
            self.issue()

    def test_restricted_or_other_facility_patient_is_not_found(self):
        self.sita.is_restricted = True
        self.sita.save()
        with self.assertRaisesMessage(QueueError, "Patient not found"):
            self.issue(self.sita)
        other = Facility.objects.create(code="B01", name="Branch", group_code="B01")
        with self.assertRaisesMessage(QueueError, "Patient not found"):
            self.issue(self.make_patient("Outside Patient Rai", facility=other))

    # --- database guards ---

    def test_database_refuses_a_duplicate_token_number(self):
        ticket = self.issue(self.sita)
        with self.assertRaises(IntegrityError), transaction.atomic():
            WalkInTicket.objects.create(
                facility=ticket.facility, department=ticket.department, practitioner=ticket.practitioner,
                schedule=ticket.schedule, patient=self.ram, session_date=ticket.session_date,
                session_start_at=ticket.session_start_at, session_end_at=ticket.session_end_at,
                token_number=1, status="waiting", approx_time=ticket.approx_time, fee_npr="505.00",
                public_code="duplicate-1",
            )


class WalkInApiTests(QueueTestBase):
    """The desk endpoints, with the real clock: the walk-in session is 3 days ahead."""

    def setUp(self):
        super().setUp()
        self.day = timezone.localdate() + dt.timedelta(days=3)
        self.session(self.day, (11, 0), (13, 0))
        self.front_office = make_staff("front", "Front office", self.facility)
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE="A01")
        self.client.force_authenticate(self.front_office)

    def next_session(self):
        return self.client.get("/api/v1/queue/walk-in/next-session/", {"practitioner_id": self.doctor.pk})

    def issue(self, patient, **body):
        return self.client.post(
            "/api/v1/queue/walk-in/tickets/",
            {"patient_id": str(patient.pk), "practitioner_id": self.doctor.pk, **body}, format="json",
        )

    def test_next_session_shows_capacity_and_tickets_left(self):
        response = self.next_session()
        self.assertEqual(response.status_code, 200, response.json())
        body = response.json()
        self.assertEqual(body["session_date"], self.day.isoformat())
        self.assertEqual((body["capacity"], body["issued"], body["tickets_left"]), (6, 0, 6))
        self.assertEqual((body["next_token"], body["room"], body["doctor_name"]), ("W-001", "Room 3", "Dr Sunita Sharma"))

    def test_front_office_issues_a_ticket(self):
        response = self.issue(self.sita, priority_reason="pregnant", payment_reference="RCPT-1")
        self.assertEqual(response.status_code, 201, response.json())
        body = response.json()
        self.assertEqual((body["token"], body["status"]), ("W-001", "issued"))
        self.assertEqual((body["uhid"], body["fee_npr"]), (self.sita.uhid, "505.00"))
        self.assertEqual((body["priority_reason"], body["issued_by"]), ("pregnant", "front"))
        after = self.next_session().json()
        self.assertEqual((after["tickets_left"], after["next_token"]), (5, "W-002"))

    def test_rule_refusals_are_409_with_a_reason(self):
        self.issue(self.sita)
        response = self.issue(self.sita)
        self.assertEqual(response.status_code, 409)
        self.assertIn("already has a walk-in ticket", response.json()["detail"])

    def test_no_session_is_404_on_preview_and_409_on_issue(self):
        DoctorSchedule.objects.all().delete()
        self.assertEqual(self.next_session().status_code, 404)
        self.assertEqual(self.issue(self.sita).status_code, 409)

    def test_bad_priority_is_400(self):
        self.assertEqual(self.issue(self.sita, priority_reason="vip").status_code, 400)

    def test_doctor_can_look_but_not_issue(self):
        self.client.force_authenticate(make_staff("doctor", "Doctor", self.facility))
        self.assertEqual(self.next_session().status_code, 200)
        self.assertEqual(self.issue(self.sita).status_code, 403)

    def test_role_without_queue_access_is_refused(self):
        self.client.force_authenticate(make_staff("pharma", "Pharmacist", self.facility))
        self.assertEqual(self.next_session().status_code, 403)
        self.assertEqual(self.issue(self.sita).status_code, 403)

    def test_queue_module_switched_off_is_refused(self):
        set_module_enabled(self.facility, "queue", False)
        self.assertEqual(self.issue(self.sita).status_code, 403)
        self.assertFalse(WalkInTicket.objects.exists())

    def test_login_required(self):
        self.assertIn(APIClient().post("/api/v1/queue/walk-in/tickets/", {}).status_code, (401, 403))