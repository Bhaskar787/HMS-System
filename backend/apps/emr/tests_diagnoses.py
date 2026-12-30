"""EMR: diagnoses are coded from the code list (demo ICD-10 for now) or written in
words; one primary per visit; removed with a reason, never deleted."""

import tempfile
from io import StringIO
from pathlib import Path

from django.core.management import CommandError, call_command
from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.emr import services as emr
from apps.emr.management.commands.load_demo_icd10 import DEMO_CODES
from apps.emr.models import Diagnosis, DiagnosisCode
from apps.emr.selectors import active_diagnoses, encounter_for_walk_in_ticket, search_diagnosis_codes
from apps.emr.tests import WalkInEncounterBase
from apps.queue import services as queue
from apps.queue.tests import make_staff


def code(value):
    return DiagnosisCode.objects.get(system="ICD10", code=value)


class CodeListTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        call_command("load_demo_icd10", stdout=StringIO())

    def write_csv(self, text):
        handle = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False, encoding="utf-8")
        handle.write(text)
        handle.close()
        self.addCleanup(Path(handle.name).unlink)
        return handle.name

    def test_demo_list_loads_once_and_is_marked_demo(self):
        call_command("load_demo_icd10", stdout=StringIO())
        self.assertEqual(DiagnosisCode.objects.count(), len(DEMO_CODES))
        self.assertEqual(set(DiagnosisCode.objects.values_list("source", flat=True)), {"demo"})

    def test_search_by_code_or_words(self):
        self.assertEqual([c.code for c in search_diagnosis_codes("j20")], ["J20.9"])
        self.assertIn("J20.9", [c.code for c in search_diagnosis_codes("bronch")])
        self.assertEqual(search_diagnosis_codes("j"), [])                       # at least 2 letters

    def test_import_replaces_demo_and_switches_off_missing_codes(self):
        licensed = 'code,title\nJ20.9,"Acute bronchitis, unspecified"\nK35.8,"Acute appendicitis, other"\n'
        call_command("load_icd_codes", self.write_csv(licensed), stdout=StringIO())
        self.assertEqual(code("J20.9").source, "import")
        self.assertEqual(code("K35.8").title, "Acute appendicitis, other")
        self.assertFalse(code("I10").is_active)                                 # not in the file: switched off
        self.assertEqual(search_diagnosis_codes("I10"), [])
        call_command("load_demo_icd10", stdout=StringIO())
        self.assertEqual(code("J20.9").source, "import")                        # demo never overwrites the real list

    def test_import_refuses_a_bad_file_and_changes_nothing(self):
        before = DiagnosisCode.objects.count()
        with self.assertRaises(CommandError):
            call_command("load_icd_codes", self.write_csv("code,title\nJ20.9,Ok\nJ20.9,Twice\n"))
        with self.assertRaises(CommandError):
            call_command("load_icd_codes", self.write_csv("code,title\n,No code\n"))
        with self.assertRaises(CommandError):
            call_command("load_icd_codes", self.write_csv("wrong,header\nA,B\n"))
        self.assertEqual(DiagnosisCode.objects.count(), before)
        self.assertEqual(code("J20.9").source, "demo")


class DiagnosisServiceTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        call_command("load_demo_icd10", stdout=StringIO())
        self.ticket = self.issue(self.sita)
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)

    def add(self, practitioner=None, **values):
        return emr.add_diagnosis(self.encounter.pk, practitioner_id=(practitioner or self.doctor).pk, **values)

    def test_coded_free_text_and_copy_of_code(self):
        primary = self.add(code_id=code("J20.9").pk, is_primary=True)
        words = self.add(text="Viral fever")
        self.assertEqual((primary.code_value, primary.code_title), ("J20.9", "Acute bronchitis, unspecified"))
        self.assertEqual((words.code_value, words.text), ("", "Viral fever"))
        DiagnosisCode.objects.filter(pk=code("J20.9").pk).update(title="Changed later")
        primary.refresh_from_db()
        self.assertEqual(primary.code_title, "Acute bronchitis, unspecified")   # the copy stays
        self.assertEqual([d.pk for d in active_diagnoses(self.encounter.pk)], [primary.pk, words.pk])

    def test_rules(self):
        self.add(code_id=code("J20.9").pk, is_primary=True)
        with self.assertRaisesRegex(emr.EncounterError, "already has a primary"):
            self.add(code_id=code("R50.9").pk, is_primary=True)
        with self.assertRaisesRegex(emr.EncounterError, "already recorded"):
            self.add(code_id=code("J20.9").pk)
        with self.assertRaisesRegex(emr.EncounterError, "Choose a code"):
            self.add(text="  ")
        DiagnosisCode.objects.filter(code="I10").update(is_active=False)
        with self.assertRaisesRegex(emr.EncounterError, "not in the active code list"):
            self.add(code_id=code("I10").pk)
        other = self.make_doctor("DOC-2", "Dr Hari Thapa", "NMC-Q-2", self.facility, self.opd)
        with self.assertRaisesRegex(emr.EncounterError, "visit's doctor"):
            self.add(practitioner=other, text="Not mine")

    def test_remove_keeps_history_and_frees_the_primary_slot(self):
        first = self.add(code_id=code("J20.9").pk, is_primary=True)
        with self.assertRaisesRegex(emr.EncounterError, "reason"):
            emr.remove_diagnosis(first.pk, encounter_id=self.encounter.pk, practitioner_id=self.doctor.pk, reason="")
        emr.remove_diagnosis(first.pk, encounter_id=self.encounter.pk, practitioner_id=self.doctor.pk,
                             reason="X-ray shows pneumonia")
        second = self.add(code_id=code("J18.9").pk, is_primary=True)
        self.assertEqual([d.pk for d in active_diagnoses(self.encounter.pk)], [second.pk])
        self.assertEqual(Diagnosis.objects.get(pk=first.pk).status, "removed")
        with self.assertRaisesRegex(emr.EncounterError, "already removed"):
            emr.remove_diagnosis(first.pk, encounter_id=self.encounter.pk, practitioner_id=self.doctor.pk, reason="x")

    def test_after_complete_allowed_but_not_on_cancelled_visit(self):
        queue.call_next(self.doctor.pk, self.facility, now=self.at(self.day, 11), scope=self.doctor_scope)
        queue.start_consultation(self.ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 1), scope=self.doctor_scope)
        queue.complete(self.ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 10), scope=self.doctor_scope)
        self.assertEqual(self.add(text="Coded after Complete").status, "active")
        cancelled = self.issue(self.ram)
        queue.cancel(cancelled.pk, "Left")
        with self.assertRaisesRegex(emr.EncounterError, "cancelled"):
            emr.add_diagnosis(encounter_for_walk_in_ticket(cancelled.pk).pk, practitioner_id=self.doctor.pk, text="x")

    def test_database_guards(self):
        self.add(code_id=code("J20.9").pk, is_primary=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Diagnosis.objects.create(encounter=self.encounter, author=self.doctor, text="Second primary",
                                     is_primary=True)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Diagnosis.objects.create(encounter=self.encounter, author=self.doctor)          # neither code nor text


class DiagnosisApiTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        call_command("load_demo_icd10", stdout=StringIO())
        self.ticket = self.issue(self.sita)
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)
        self.url = f"/api/v1/emr/encounters/{self.encounter.pk}/diagnoses/"
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)

    def test_search_add_list_and_remove(self):
        self.client.force_authenticate(self.doctor.staff.user)
        found = self.client.get("/api/v1/emr/diagnosis-codes/?q=bronch")
        self.assertEqual(found.status_code, 200)
        picked = found.data[0]
        self.assertEqual((picked["code"], picked["source"]), ("J20.9", "demo"))
        added = self.client.post(self.url, {"code_id": picked["id"], "is_primary": True}, format="json")
        self.assertEqual(added.status_code, 201, added.content)
        self.assertEqual(self.client.post(self.url, {"text": "Viral fever"}, format="json").status_code, 201)
        listed = self.client.get(self.url)
        self.assertEqual([row["is_primary"] for row in listed.data], [True, False])
        removed = self.client.post(f"{self.url}{added.data['id']}/remove/", {"reason": "Wrong"}, format="json")
        self.assertEqual((removed.status_code, removed.data["status"]), (200, "removed"))
        for action in ("added", "viewed", "removed"):
            self.assertTrue(SecurityAuditEvent.objects.filter(action=f"emr.diagnosis.{action}").exists(), action)

    def test_bad_input_and_permissions(self):
        self.client.force_authenticate(self.doctor.staff.user)
        self.assertEqual(self.client.get("/api/v1/emr/diagnosis-codes/?q=j").status_code, 400)
        self.assertEqual(self.client.post(self.url, {"text": ""}, format="json").status_code, 409)
        self.client.force_authenticate(make_staff("dx-nurse", "Nurse", self.facility))
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, {"text": "x"}, format="json").status_code, 403)
        self.client.force_authenticate(make_staff("dx-front", "Front office", self.facility))
        self.assertEqual(self.client.get("/api/v1/emr/diagnosis-codes/?q=fever").status_code, 403)