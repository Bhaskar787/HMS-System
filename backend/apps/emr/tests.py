"""EMR : the encounter (visit folder) opens on arrival, follows the doctor's
start and complete, and is cancelled when the visit is cancelled or a no-show."""

import datetime as dt

from django.db import IntegrityError, transaction
from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.emr import services as emr
from apps.emr.bsdate import bs_year
from apps.emr.models import Encounter
from apps.emr.selectors import encounter_for_appointment, encounter_for_walk_in_ticket, encounter_summary
from apps.patients.models import Patient
from apps.queue import services as queue
from apps.queue.models import WalkInTicket
from apps.queue.tests import QueueTestBase, make_staff
from apps.scheduling import services as scheduling
from apps.scheduling.models import Appointment, Slot
from apps.scheduling.services import generate_slots
from apps.scheduling.tests import book, check_in, complete, start_consultation
from apps.scheduling.tests_helpers import admin_scope

NPT = timezone.get_current_timezone()


class BsYearTests(TestCase):
    def test_new_year_boundary(self):
        self.assertEqual(bs_year(dt.date(2026, 4, 13)), 2082)       # 30 Chaitra 2082
        self.assertEqual(bs_year(dt.date(2026, 4, 14)), 2083)       # 1 Baisakh 2083

    def test_moment_is_read_in_nepal_time(self):
        # 18:30 UTC on 13 April is 00:15 on 14 April in Nepal (UTC+05:45).
        self.assertEqual(bs_year(dt.datetime(2026, 4, 13, 18, 30, tzinfo=dt.timezone.utc)), 2083)
        self.assertEqual(bs_year(dt.datetime(2026, 4, 13, 18, 0, tzinfo=dt.timezone.utc)), 2082)

    def test_number_format(self):
        self.assertEqual(emr.encounter_number(2083, 1234), "OP-2083-0001234")


class WalkInEncounterBase(QueueTestBase):
    """Session day is tomorrow, walk-in 11:00 to 13:00. EMR is switched on."""

    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "emr", True)
        self.day = timezone.localdate() + dt.timedelta(days=1)
        self.session(self.day, (11, 0), (13, 0))
        from apps.queue.authorization import QueueScope
        self.doctor_scope = QueueScope(self.doctor.staff.user_id, self.facility.pk, self.opd.pk, "emr.write")

    def issue(self, patient, hour=10, day=None):
        return queue.issue_ticket(patient.pk, self.doctor.pk, self.facility, scope=self.issue_scope, now=self.at(day or self.day, hour))


class WalkInEncounterTests(WalkInEncounterBase):
    def test_same_day_ticket_opens_numbered_encounter(self):
        w1, w2 = self.issue(self.sita), self.issue(self.ram)
        e1, e2 = encounter_for_walk_in_ticket(w1.pk), encounter_for_walk_in_ticket(w2.pk)
        year = bs_year(self.at(self.day, 10))
        self.assertEqual((e1.number, e2.number), (f"OP-{year}-0000001", f"OP-{year}-0000002"))
        self.assertEqual(e1.status, Encounter.Status.OPEN)
        self.assertEqual((e1.patient_id, e1.practitioner_id, e1.department_id), (self.sita.pk, self.doctor.pk, self.opd.pk))
        self.assertEqual(e1.opened_at, self.at(self.day, 10))

    def test_future_ticket_opens_encounter_at_check_in(self):
        ticket = self.issue(self.sita, day=self.day - dt.timedelta(days=1))
        self.assertEqual(ticket.status, WalkInTicket.Status.ISSUED)
        self.assertIsNone(encounter_for_walk_in_ticket(ticket.pk))
        queue.check_in(ticket.pk, now=self.at(self.day, 10, 30))
        self.assertEqual(encounter_for_walk_in_ticket(ticket.pk).status, Encounter.Status.OPEN)

    def test_doctor_start_and_complete(self):
        ticket = self.issue(self.sita)
        queue.call_next(self.doctor.pk, self.facility, now=self.at(self.day, 11), scope=self.doctor_scope)
        queue.start_consultation(ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 2), scope=self.doctor_scope)
        encounter = encounter_for_walk_in_ticket(ticket.pk)
        self.assertEqual(encounter.status, Encounter.Status.IN_CONSULTATION)
        self.assertEqual(encounter.consultation_started_at, self.at(self.day, 11, 2))
        queue.complete(ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 15), scope=self.doctor_scope)
        encounter.refresh_from_db()
        self.assertEqual(encounter.status, Encounter.Status.COMPLETED)
        self.assertEqual(encounter.closed_at, self.at(self.day, 11, 15))

    def test_sent_back_patient_keeps_open_encounter(self):
        ticket = self.issue(self.sita)
        queue.call_next(self.doctor.pk, self.facility, now=self.at(self.day, 11), scope=self.doctor_scope)
        queue.send_back(ticket.pk, self.doctor.pk, scope=self.doctor_scope)
        self.assertEqual(encounter_for_walk_in_ticket(ticket.pk).status, Encounter.Status.OPEN)

    def test_cancelled_ticket_cancels_encounter(self):
        ticket = self.issue(self.sita)
        queue.cancel(ticket.pk, "Left the hospital", now=self.at(self.day, 10, 20))
        encounter = encounter_for_walk_in_ticket(ticket.pk)
        self.assertEqual(encounter.status, Encounter.Status.CANCELLED)
        self.assertIn("Left the hospital", encounter.cancel_reason)

    def test_nightly_no_show_cancels_open_encounters_only(self):
        seen, missed = self.issue(self.sita), self.issue(self.ram)
        queue.call_next(self.doctor.pk, self.facility, now=self.at(self.day, 11), scope=self.doctor_scope)
        queue.start_consultation(seen.pk, self.doctor.pk, now=self.at(self.day, 11, 1), scope=self.doctor_scope)
        queue.complete(seen.pk, self.doctor.pk, now=self.at(self.day, 11, 10), scope=self.doctor_scope)
        self.assertEqual(queue.mark_walk_in_no_shows(now=self.at(self.day + dt.timedelta(days=1), 0, 30)), 1)
        self.assertEqual(encounter_for_walk_in_ticket(missed.pk).status, Encounter.Status.CANCELLED)
        self.assertEqual(encounter_for_walk_in_ticket(seen.pk).status, Encounter.Status.COMPLETED)

    def test_emr_switched_off_opens_nothing(self):
        set_module_enabled(self.facility, "emr", False)
        ticket = self.issue(self.sita)
        self.assertIsNone(encounter_for_walk_in_ticket(ticket.pk))
        # Doctor consultation requires the enabled EMR permission module.
        from rest_framework.exceptions import PermissionDenied
        with self.assertRaises(PermissionDenied):
            queue.call_next(self.doctor.pk, self.facility, now=self.at(self.day, 11), scope=self.doctor_scope)
        self.assertFalse(Encounter.objects.exists())


class EncounterServiceRuleTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.ticket = self.issue(self.sita)
        self.visit = emr.Visit(
            facility_id=self.facility.pk, department_id=self.opd.pk, patient_id=self.sita.pk,
            practitioner_id=self.doctor.pk, walk_in_ticket_id=self.ticket.pk,
        )

    def test_open_twice_returns_the_same_encounter(self):
        first = encounter_for_walk_in_ticket(self.ticket.pk)
        self.assertEqual(emr.open_encounter(self.visit).pk, first.pk)
        self.assertEqual(Encounter.objects.count(), 1)

    def test_start_opens_missing_encounter(self):
        Encounter.objects.all().delete()                  # as if the patient arrived before EMR was on
        encounter = emr.start_consultation(self.visit)
        self.assertEqual(encounter.status, Encounter.Status.IN_CONSULTATION)

    def test_cancelled_encounter_cannot_start_or_complete(self):
        emr.cancel(walk_in_ticket_id=self.ticket.pk, reason="test")
        with self.assertRaises(emr.EncounterError):
            emr.start_consultation(self.visit)
        with self.assertRaises(emr.EncounterError):
            emr.complete(self.visit)

    def test_seen_patient_cannot_be_cancelled(self):
        emr.start_consultation(self.visit)
        with self.assertRaisesRegex(emr.EncounterError, "cannot be cancelled"):
            emr.cancel(walk_in_ticket_id=self.ticket.pk, reason="test")

    def test_visit_needs_exactly_one_source(self):
        with self.assertRaises(emr.EncounterError):
            emr.cancel(reason="no source")

    def test_number_restarts_each_bs_year(self):
        other = self.issue(self.ram)
        Encounter.objects.all().delete()
        old = emr.open_encounter(self.visit, now=dt.datetime(2026, 4, 13, 10, tzinfo=NPT))
        new = emr.open_encounter(
            emr.Visit(self.facility.pk, self.opd.pk, self.ram.pk, self.doctor.pk, walk_in_ticket_id=other.pk),
            now=dt.datetime(2026, 4, 14, 10, tzinfo=NPT),
        )
        # Separate counters per BS year: nothing was numbered in 2082 before, so it starts at 1.
        self.assertEqual(old.number, "OP-2082-0000001")
        self.assertTrue(new.number.startswith("OP-2083-"))

    def test_database_allows_one_encounter_per_ticket(self):
        existing = encounter_for_walk_in_ticket(self.ticket.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Encounter.objects.create(
                facility=self.facility, department=self.opd, patient=self.sita, practitioner=self.doctor,
                walk_in_ticket=self.ticket, number="OP-2083-9999999", bs_year=2083,
                opened_at=existing.opened_at,
            )

    def test_database_requires_exactly_one_source(self):
        existing = encounter_for_walk_in_ticket(self.ticket.pk)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Encounter.objects.create(
                facility=self.facility, department=self.opd, patient=self.sita, practitioner=self.doctor,
                number="OP-2083-9999998", bs_year=2083, opened_at=existing.opened_at,
            )

    def test_summary_for_other_modules_has_no_clinical_content(self):
        summary = encounter_summary(encounter_for_walk_in_ticket(self.ticket.pk).pk)
        self.assertEqual(summary["status"], "open")
        self.assertEqual(set(summary), {"id", "number", "encounter_type", "status", "facility_id", "department_id",
                                        "patient_id", "practitioner_id", "opened_at", "closed_at"})


class AppointmentEncounterTests(QueueTestBase):
    """Appointment: check-in opens the encounter, start and complete follow it."""

    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "emr", True)
        day = timezone.localdate() + dt.timedelta(days=7)
        self.session(day, (9, 0), (12, 0), kind="appointment", minutes=10)
        generate_slots(day, day)
        self.appointment = book(self.sita.pk, Slot.objects.order_by("start_at").first().pk)

    def test_full_appointment_visit(self):
        self.assertIsNone(encounter_for_appointment(self.appointment.pk))
        check_in(self.appointment.pk)
        encounter = encounter_for_appointment(self.appointment.pk)
        self.assertEqual(encounter.status, Encounter.Status.OPEN)
        self.assertIsNone(encounter.walk_in_ticket_id)
        start_consultation(self.appointment.pk)
        encounter.refresh_from_db()
        self.assertEqual(encounter.status, Encounter.Status.IN_CONSULTATION)
        complete(self.appointment.pk)
        encounter.refresh_from_db()
        self.assertEqual(encounter.status, Encounter.Status.COMPLETED)
        self.assertEqual(Appointment.objects.get(pk=self.appointment.pk).status, Appointment.Status.COMPLETED)

    def test_cancelled_booking_never_opens_an_encounter(self):
        scheduling.cancel(self.appointment.pk, "Patient called", scope=admin_scope(self.facility.pk))
        self.assertFalse(Encounter.objects.exists())


class EncounterApiTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.ticket = self.issue(self.sita)
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)

    def login(self, role):
        user = make_staff(f"user-{role.lower().replace(' ', '-')}", role, self.facility)
        self.client.force_authenticate(user)
        return user

    def test_treating_doctor_reads_encounter_by_ticket_and_view_is_audited(self):
        self.client.force_authenticate(self.doctor.staff.user)
        response = self.client.get(f"/api/v1/emr/encounters/?walk_in_ticket={self.ticket.pk}")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([row["number"] for row in response.data], [self.encounter.number])
        self.assertEqual(response.data[0]["source"], "walk_in")
        self.assertEqual(response.data[0]["patient_uhid"], self.sita.uhid)
        detail = self.client.get(f"/api/v1/emr/encounters/{self.encounter.pk}/")
        self.assertEqual(detail.status_code, 200)
        self.assertTrue(SecurityAuditEvent.objects.filter(
            action="emr.encounter.viewed", resource_id=str(self.encounter.pk)).exists())

    def test_is_my_visit_only_for_the_visits_doctor(self):
        self.client.force_authenticate(self.doctor.staff.user)
        self.assertTrue(self.client.get(f"/api/v1/emr/encounters/{self.encounter.pk}/").data["is_my_visit"])
        self.login("Nurse")
        self.assertEqual(self.client.get(f"/api/v1/emr/encounters/{self.encounter.pk}/").status_code, 404)

    def test_list_needs_a_filter(self):
        self.login("Doctor")
        self.assertEqual(self.client.get("/api/v1/emr/encounters/").status_code, 400)

    def test_restricted_patient_is_hidden(self):
        Patient.objects.filter(pk=self.sita.pk).update(is_restricted=True)
        self.login("Doctor")
        self.assertEqual(self.client.get(f"/api/v1/emr/encounters/{self.encounter.pk}/").status_code, 404)
        self.assertEqual(self.client.get(f"/api/v1/emr/encounters/?patient={self.sita.pk}").data, [])

    def test_module_off_refuses(self):
        queue.cancel(self.ticket.pk, "Visit cancelled")
        set_module_enabled(self.facility, "emr", False)
        self.login("Doctor")
        self.assertEqual(self.client.get(f"/api/v1/emr/encounters/{self.encounter.pk}/").status_code, 403)

    def test_no_create_endpoint(self):
        self.login("Doctor")
        self.assertEqual(self.client.post("/api/v1/emr/encounters/", {}, format="json").status_code, 405)
