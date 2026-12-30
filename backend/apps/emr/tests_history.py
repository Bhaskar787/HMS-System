"""EMR: a patient's past visits, newest first, each summarised with its complaint,
diagnoses, latest vitals and medicines."""

import datetime as dt
from decimal import Decimal
from io import StringIO

from django.core.management import call_command
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.emr import services as emr
from apps.emr.models import DiagnosisCode, Encounter
from apps.emr.selectors import encounter_for_walk_in_ticket, patient_history
from apps.emr.tests import WalkInEncounterBase
from apps.patients.models import Patient
from apps.queue import services as queue
from apps.queue.tests import make_staff


class HistoryBase(WalkInEncounterBase):
    """Sita visits tomorrow (fever, bronchitis, amoxicillin) and again the day after
    (follow-up). Ram's visit must never show in Sita's history."""

    def setUp(self):
        super().setUp()
        call_command("load_demo_icd10", stdout=StringIO())
        self.day2 = self.day + dt.timedelta(days=1)
        self.session(self.day2, (11, 0), (13, 0))

        first_ticket = self.issue(self.sita)
        self.first = encounter_for_walk_in_ticket(first_ticket.pk)
        emr.record_vitals(self.first.pk, values={"temperature_c": Decimal("38.6"), "pulse": 96},
                          now=self.at(self.day, 10, 5))
        wrong = emr.record_vitals(self.first.pk, values={"bp_systolic": 180, "bp_diastolic": 110},
                                  now=self.at(self.day, 10, 6))
        emr.record_vitals(self.first.pk, values={"bp_systolic": 120, "bp_diastolic": 80}, corrects_id=wrong.pk,
                          now=self.at(self.day, 10, 7))
        emr.save_note_draft(self.first.pk, practitioner_id=self.doctor.pk, fields={"chief_complaint": "Fever, cough"})
        bronchitis = DiagnosisCode.objects.get(code="J20.9")
        emr.add_diagnosis(self.first.pk, practitioner_id=self.doctor.pk, code_id=bronchitis.pk, is_primary=True)
        emr.add_diagnosis(self.first.pk, practitioner_id=self.doctor.pk, text="Viral fever")
        emr.issue_prescription(self.first.pk, practitioner_id=self.doctor.pk, now=self.at(self.day, 10, 30), items=[
            {"drug_name": "Amoxicillin", "strength": "500 mg", "form": "capsule", "dose": "1 capsule",
             "frequency": "TDS", "duration_days": 5, "quantity": 15}])
        queue.call_next(self.doctor.pk, self.facility, now=self.at(self.day, 11), scope=self.doctor_scope)
        queue.start_consultation(first_ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 1), scope=self.doctor_scope)
        queue.complete(first_ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 20), scope=self.doctor_scope)

        second_ticket = self.issue(self.sita, day=self.day2)
        self.second = encounter_for_walk_in_ticket(second_ticket.pk)
        self.cancelled_ticket = self.issue(self.ram, day=self.day2)
        queue.cancel(self.cancelled_ticket.pk, "Left")


class HistorySelectorTests(HistoryBase):
    def test_newest_first_with_summary(self):
        visits = patient_history(self.facility, self.sita.pk, authorized=Encounter.objects.all())
        self.assertEqual([v.pk for v in visits], [self.second.pk, self.first.pk])
        first = visits[1]
        self.assertEqual(first.note.chief_complaint, "Fever, cough")
        self.assertEqual([d.code_value for d in first.current_diagnoses if d.is_primary], ["J20.9"])
        self.assertEqual(first.current_vitals[0].bp_systolic, 120)           # the correction, not the mistake
        self.assertEqual(first.issued_prescriptions[0].items.get().drug_name, "Amoxicillin")

    def test_paging_and_other_patients(self):
        page2 = patient_history(self.facility, self.sita.pk, authorized=Encounter.objects.all(), before_id=self.second.pk)
        self.assertEqual([v.pk for v in page2], [self.first.pk])
        self.assertEqual(patient_history(self.facility, self.sita.pk, authorized=Encounter.objects.all(), limit=1)[0].pk, self.second.pk)
        self.assertEqual(patient_history(self.facility, self.ram.pk, authorized=Encounter.objects.all()), [])    # Ram's only visit was cancelled

    def test_restricted_patient_shows_nothing(self):
        Patient.objects.filter(pk=self.sita.pk).update(is_restricted=True)
        self.assertEqual(patient_history(self.facility, self.sita.pk, authorized=Encounter.objects.all()), [])


class HistoryApiTests(HistoryBase):
    def setUp(self):
        super().setUp()
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)
        self.url = f"/api/v1/emr/encounters/history/?patient={self.sita.pk}"

    def test_doctor_sees_summarised_history_and_view_is_audited(self):
        self.client.force_authenticate(self.doctor.staff.user)
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual([row["number"] for row in response.data], [self.second.number, self.first.number])
        first = response.data[1]
        self.assertEqual(first["chief_complaint"], "Fever, cough")
        self.assertEqual(first["note_status"], "draft")
        self.assertEqual([(d["code"], d["is_primary"]) for d in first["diagnoses"]], [("J20.9", True), ("", False)])
        self.assertEqual(first["latest_vitals"]["bp_systolic"], 120)
        self.assertEqual(first["medicines"][0]["drug_name"], "Amoxicillin")
        self.assertEqual(response.data[0]["latest_vitals"], None)
        self.assertTrue(SecurityAuditEvent.objects.filter(action="emr.history.viewed").exists())

    def test_paging_and_validation(self):
        self.client.force_authenticate(self.doctor.staff.user)
        page2 = self.client.get(f"{self.url}&before={self.second.pk}&limit=1")
        self.assertEqual([row["id"] for row in page2.data], [self.first.pk])
        self.assertEqual(self.client.get("/api/v1/emr/encounters/history/").status_code, 400)   # patient required
        self.assertEqual(self.client.get(f"{self.url}&limit=500").status_code, 400)

    def test_front_office_cannot_read_history(self):
        self.client.force_authenticate(make_staff("hist-front", "Front office", self.facility))
        self.assertEqual(self.client.get(self.url).status_code, 403)