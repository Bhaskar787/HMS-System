"""EMR: the visit's doctor issues a prescription in one step; it is never edited,
only cancelled with a reason. Controlled drugs need a valid council registration."""

import datetime as dt

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.emr import services as emr
from apps.emr.models import Prescription, PrescriptionItem
from apps.emr.selectors import encounter_for_walk_in_ticket, prescription_for_dispense, prescriptions_for_encounter
from apps.emr.tests import WalkInEncounterBase
from apps.identity.models import PractitionerProfile
from apps.queue import services as queue
from apps.queue.tests import make_staff

AMOXICILLIN = {"drug_name": "Amoxicillin", "strength": "500 mg", "form": "capsule", "dose": "1 capsule",
               "route": "oral", "frequency": "TDS", "duration_days": 5, "quantity": 15, "instructions": "after food"}
PARACETAMOL = {"drug_name": "Paracetamol", "strength": "500 mg", "form": "tablet", "dose": "1 tablet",
               "route": "oral", "frequency": "SOS", "duration_days": 3, "quantity": 10}
TRAMADOL = {"drug_name": "Tramadol", "strength": "50 mg", "form": "capsule", "dose": "1 capsule",
            "route": "oral", "frequency": "BD", "duration_days": 3, "quantity": 6, "controlled": True}


class PrescriptionServiceTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.ticket = self.issue(self.sita)
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)
        self.now = self.at(self.day, 10, 20)

    def issue_rx(self, *items, practitioner=None, now=None):
        return emr.issue_prescription(self.encounter.pk, practitioner_id=(practitioner or self.doctor).pk,
                                      items=[dict(item) for item in items], advice="Plenty of fluids",
                                      now=now or self.now)

    def test_issue_with_lines_and_registration_snapshot(self):
        rx = self.issue_rx(AMOXICILLIN, PARACETAMOL)
        self.assertEqual((rx.status, rx.prescriber_registration_no, rx.issued_at), ("issued", "NMC-Q-1", self.now))
        self.assertEqual([(i.line_no, i.drug_name) for i in rx.items.all()], [(1, "Amoxicillin"), (2, "Paracetamol")])
        PractitionerProfile.objects.filter(pk=self.doctor.pk).update(registration_no="NMC-CHANGED")
        rx.refresh_from_db()
        self.assertEqual(rx.prescriber_registration_no, "NMC-Q-1")     # the copy made at issue time stays

    def test_needs_lines_and_no_duplicates(self):
        with self.assertRaisesRegex(emr.EncounterError, "at least one"):
            self.issue_rx()
        with self.assertRaisesRegex(emr.EncounterError, "listed twice"):
            self.issue_rx(AMOXICILLIN, dict(AMOXICILLIN, drug_name=" amoxicillin "))
        self.assertEqual(self.issue_rx(AMOXICILLIN, dict(AMOXICILLIN, strength="250 mg")).items.count(), 2)

    def test_only_the_visits_doctor_and_only_while_open(self):
        other = self.make_doctor("DOC-2", "Dr Hari Thapa", "NMC-Q-2", self.facility, self.opd)
        with self.assertRaisesRegex(emr.EncounterError, "visit's doctor"):
            self.issue_rx(PARACETAMOL, practitioner=other)
        queue.call_next(self.doctor.pk, self.facility, now=self.at(self.day, 11), scope=self.doctor_scope)
        queue.start_consultation(self.ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 1), scope=self.doctor_scope)
        queue.complete(self.ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 10), scope=self.doctor_scope)
        with self.assertRaisesRegex(emr.EncounterError, "open visit"):
            self.issue_rx(PARACETAMOL, now=self.at(self.day, 11, 20))

    def test_controlled_drug_needs_valid_registration(self):
        self.assertTrue(self.issue_rx(TRAMADOL).items.get().controlled)
        PractitionerProfile.objects.filter(pk=self.doctor.pk).update(valid_until=self.day - dt.timedelta(days=1))
        with self.assertRaisesRegex(emr.EncounterError, "expired"):
            self.issue_rx(TRAMADOL)
        self.assertEqual(self.issue_rx(PARACETAMOL).items.count(), 1)  # non-controlled is still allowed

    def test_cancel_with_reason_by_prescriber_only(self):
        rx = self.issue_rx(AMOXICILLIN)
        other = self.make_doctor("DOC-2", "Dr Hari Thapa", "NMC-Q-2", self.facility, self.opd)
        with self.assertRaisesRegex(emr.EncounterError, "issued this prescription"):
            emr.cancel_prescription(rx.pk, encounter_id=self.encounter.pk, practitioner_id=other.pk, reason="x")
        with self.assertRaisesRegex(emr.EncounterError, "reason"):
            emr.cancel_prescription(rx.pk, encounter_id=self.encounter.pk, practitioner_id=self.doctor.pk, reason=" ")
        emr.cancel_prescription(rx.pk, encounter_id=self.encounter.pk, practitioner_id=self.doctor.pk,
                                reason="Wrong strength")
        rx.refresh_from_db()
        self.assertEqual((rx.status, rx.cancel_reason), ("cancelled", "Wrong strength"))
        self.assertIsNone(prescription_for_dispense(rx.pk))                  # pharmacy no longer sees it
        self.assertEqual(list(prescriptions_for_encounter(self.encounter.pk)), [rx])   # but history keeps it
        with self.assertRaisesRegex(emr.EncounterError, "already cancelled"):
            emr.cancel_prescription(rx.pk, encounter_id=self.encounter.pk, practitioner_id=self.doctor.pk, reason="y")

    def test_pharmacy_selector_returns_patient_and_lines(self):
        rx = self.issue_rx(AMOXICILLIN)
        found = prescription_for_dispense(rx.pk)
        self.assertEqual((found.encounter.patient_id, found.items.get().quantity), (self.sita.pk, 15))

    def test_database_guards(self):
        rx = self.issue_rx(AMOXICILLIN)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PrescriptionItem.objects.create(prescription=rx, line_no=1, drug_name="Again", form="tablet", dose="1",
                                            frequency="OD", duration_days=1, quantity=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            PrescriptionItem.objects.create(prescription=rx, line_no=2, drug_name="X", form="tablet", dose="1",
                                            frequency="OD", duration_days=0, quantity=1)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Prescription.objects.filter(pk=rx.pk).update(status="cancelled")        # cancelled without a time


class PrescriptionApiTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.ticket = self.issue(self.sita)
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)
        # The test session is tomorrow; move the arrival into the past so "now" is inside the visit.
        type(self.encounter).objects.filter(pk=self.encounter.pk).update(opened_at=timezone.now() - dt.timedelta(hours=1))
        self.url = f"/api/v1/emr/encounters/{self.encounter.pk}/prescriptions/"
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)

    def test_doctor_issues_lists_and_cancels(self):
        self.client.force_authenticate(self.doctor.staff.user)
        created = self.client.post(self.url, {"items": [AMOXICILLIN, PARACETAMOL], "advice": "Rest"}, format="json")
        self.assertEqual(created.status_code, 201, created.content)
        self.assertEqual(created.data["items"][0]["frequency_label"], "Three times a day")
        listed = self.client.get(self.url)
        self.assertEqual([row["id"] for row in listed.data], [created.data["id"]])
        cancelled = self.client.post(f"{self.url}{created.data['id']}/cancel/", {"reason": "Allergy"}, format="json")
        self.assertEqual((cancelled.status_code, cancelled.data["status"]), (200, "cancelled"))
        for action in ("issued", "viewed", "cancelled"):
            self.assertTrue(SecurityAuditEvent.objects.filter(action=f"emr.prescription.{action}").exists(), action)

    def test_bad_input(self):
        self.client.force_authenticate(self.doctor.staff.user)
        self.assertEqual(self.client.post(self.url, {"items": []}, format="json").status_code, 400)
        bad = dict(AMOXICILLIN, frequency="EVERY_HOUR")
        self.assertEqual(self.client.post(self.url, {"items": [bad]}, format="json").status_code, 400)
        twice = {"items": [AMOXICILLIN, AMOXICILLIN]}
        self.assertEqual(self.client.post(self.url, twice, format="json").status_code, 409)

    def test_nurse_reads_but_cannot_prescribe(self):
        self.client.force_authenticate(make_staff("rx-nurse", "Nurse", self.facility))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, {"items": [PARACETAMOL]}, format="json").status_code, 403)

    def test_cancel_of_another_visits_prescription_is_not_found(self):
        self.client.force_authenticate(self.doctor.staff.user)
        rx = self.client.post(self.url, {"items": [PARACETAMOL]}, format="json").data
        other_ticket = self.issue(self.ram)
        other = encounter_for_walk_in_ticket(other_ticket.pk)
        response = self.client.post(f"/api/v1/emr/encounters/{other.pk}/prescriptions/{rx['id']}/cancel/",
                                    {"reason": "x"}, format="json")
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["detail"], "Prescription not found.")