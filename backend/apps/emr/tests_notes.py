"""EMR: the doctor's note is drafted, signed and then locked; later additions are
addenda. Two people saving the same draft cannot overwrite each other."""

from django.db import IntegrityError, transaction
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.emr import services as emr
from apps.emr.models import ClinicalNote, NoteAddendum
from apps.emr.selectors import encounter_for_walk_in_ticket, note_for_encounter, note_status
from apps.emr.tests import WalkInEncounterBase
from apps.queue import services as queue
from apps.queue.tests import make_staff


class NoteServiceTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.ticket = self.issue(self.sita)
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)
        self.other_doctor = self.make_doctor("DOC-2", "Dr Hari Thapa", "NMC-Q-2", self.facility, self.opd)

    def draft(self, version=None, practitioner=None, **fields):
        return emr.save_note_draft(self.encounter.pk, practitioner_id=(practitioner or self.doctor).pk,
                                   fields=fields, expected_version=version)

    def test_draft_create_update_and_sign(self):
        note = self.draft(chief_complaint="Fever and cough for 3 days")
        self.assertEqual((note.status, note.version, note.author_id), ("draft", 1, self.doctor.pk))
        self.assertEqual(note_status(self.encounter.pk), "draft")
        note = self.draft(version=1, examination="Chest: scattered crackles", plan="Rest, fluids")
        self.assertEqual(note.version, 2)
        self.assertEqual(note.chief_complaint, "Fever and cough for 3 days")    # untouched sections are kept
        signed = emr.sign_note(self.encounter.pk, practitioner_id=self.doctor.pk, expected_version=2)
        self.assertEqual((signed.status, signed.version), ("signed", 3))
        self.assertIsNotNone(signed.signed_at)
        self.assertEqual(note_status(self.encounter.pk), "signed")

    def test_stale_version_is_refused(self):
        self.draft(chief_complaint="Headache")
        self.draft(version=1, history="Two days")                                  # now version 2
        with self.assertRaises(emr.NoteVersionConflict):
            self.draft(version=1, history="Overwrites the other tab")
        self.assertEqual(note_for_encounter(self.encounter.pk).history, "Two days")
        with self.assertRaises(emr.NoteVersionConflict):
            self.draft(history="No version sent")

    def test_signed_note_is_locked(self):
        self.draft(chief_complaint="Headache")
        emr.sign_note(self.encounter.pk, practitioner_id=self.doctor.pk, expected_version=1)
        with self.assertRaisesRegex(emr.EncounterError, "signed and locked"):
            self.draft(version=2, plan="Changed later")
        with self.assertRaisesRegex(emr.EncounterError, "already signed"):
            emr.sign_note(self.encounter.pk, practitioner_id=self.doctor.pk, expected_version=2)

    def test_sign_needs_a_chief_complaint(self):
        self.draft(plan="Review in a week")
        with self.assertRaisesRegex(emr.EncounterError, "chief complaint"):
            emr.sign_note(self.encounter.pk, practitioner_id=self.doctor.pk, expected_version=1)

    def test_only_the_visits_doctor_writes_the_note(self):
        with self.assertRaisesRegex(emr.EncounterError, "Only the visit's doctor"):
            self.draft(practitioner=self.other_doctor, chief_complaint="Not my patient")

    def test_addendum_after_signing_by_treating_doctor(self):
        self.draft(chief_complaint="Fever")
        with self.assertRaisesRegex(emr.EncounterError, "signed note"):
            emr.add_addendum(self.encounter.pk, practitioner_id=self.doctor.pk, text="Too early")
        emr.sign_note(self.encounter.pk, practitioner_id=self.doctor.pk, expected_version=1)
        with self.assertRaisesRegex(emr.EncounterError, "visit’s doctor"):
            emr.add_addendum(self.encounter.pk, practitioner_id=self.other_doctor.pk, text="Unauthorized")
        emr.add_addendum(self.encounter.pk, practitioner_id=self.doctor.pk, text="CBC: WBC 14,000")
        note = note_for_encounter(self.encounter.pk)
        self.assertEqual([a.text for a in note.addenda.all()], ["CBC: WBC 14,000"])
        with self.assertRaisesRegex(emr.EncounterError, "addendum text"):
            emr.add_addendum(self.encounter.pk, practitioner_id=self.doctor.pk, text="   ")

    def test_note_can_be_finished_after_complete_but_not_on_cancelled_visit(self):
        queue.call_next(self.doctor.pk, self.facility, now=self.at(self.day, 11), scope=self.doctor_scope)
        queue.start_consultation(self.ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 1), scope=self.doctor_scope)
        queue.complete(self.ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 10), scope=self.doctor_scope)
        self.assertEqual(self.draft(chief_complaint="Written after Complete").status, "draft")
        cancelled_ticket = self.issue(self.ram)
        queue.cancel(cancelled_ticket.pk, "Left")
        with self.assertRaisesRegex(emr.EncounterError, "cancelled"):
            emr.save_note_draft(encounter_for_walk_in_ticket(cancelled_ticket.pk).pk, practitioner_id=self.doctor.pk,
                                fields={"chief_complaint": "x"})

    def test_database_guards(self):
        note = self.draft(chief_complaint="Fever")
        with self.assertRaises(IntegrityError), transaction.atomic():
            ClinicalNote.objects.filter(pk=note.pk).update(status="signed")            # signed without a time
        with self.assertRaises(IntegrityError), transaction.atomic():
            ClinicalNote.objects.create(encounter=self.encounter, author=self.doctor)  # second note for one visit
        with self.assertRaises(IntegrityError), transaction.atomic():
            NoteAddendum.objects.create(note=note, author=self.doctor, text="")


class NoteApiTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.ticket = self.issue(self.sita)
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)
        self.base = f"/api/v1/emr/encounters/{self.encounter.pk}/note/"
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)

    def as_user(self, user):
        self.client.force_authenticate(user)

    def test_doctor_drafts_signs_and_other_doctor_adds_addendum(self):
        self.as_user(self.doctor.staff.user)
        self.assertEqual(self.client.get(self.base).status_code, 404)                     # no note yet
        created = self.client.put(self.base, {"chief_complaint": "Fever"}, format="json")
        self.assertEqual(created.status_code, 200, created.content)
        self.assertEqual(created.data["version"], 1)
        updated = self.client.put(self.base, {"plan": "Paracetamol", "version": 1}, format="json")
        self.assertEqual(updated.data["version"], 2)
        stale = self.client.put(self.base, {"plan": "Old tab", "version": 1}, format="json")
        self.assertEqual(stale.status_code, 409)
        signed = self.client.post(self.base + "sign/", {"version": 2}, format="json")
        self.assertEqual((signed.status_code, signed.data["status"]), (200, "signed"))
        self.assertEqual(self.client.put(self.base, {"plan": "x", "version": 3}, format="json").status_code, 409)

        other = self.make_doctor("DOC-2", "Dr Hari Thapa", "NMC-Q-2", self.facility, self.opd)
        self.as_user(other.staff.user)
        added = self.client.post(self.base + "addenda/", {"text": "X-ray: no consolidation"}, format="json")
        self.assertEqual(added.status_code, 404)
        self.as_user(self.doctor.staff.user)
        added = self.client.post(self.base + "addenda/", {"text": "X-ray: no consolidation"}, format="json")
        self.assertEqual(added.status_code, 201, added.content)
        self.assertEqual(self.client.get(self.base).data["addenda"][0]["author_name"], self.doctor.staff.full_name)
        for action in ("saved", "signed", "addendum_added", "viewed"):
            self.assertTrue(SecurityAuditEvent.objects.filter(action=f"emr.note.{action}").exists(), action)

    def test_nurse_without_treatment_assignment_cannot_read_or_write(self):
        self.as_user(self.doctor.staff.user)
        self.client.put(self.base, {"chief_complaint": "Fever"}, format="json")
        self.as_user(make_staff("note-nurse", "Nurse", self.facility))
        self.assertEqual(self.client.get(self.base).status_code, 404)
        self.assertEqual(self.client.put(self.base, {"plan": "x", "version": 1}, format="json").status_code, 403)

    def test_doctor_without_practitioner_profile_is_refused(self):
        self.as_user(make_staff("note-dr-noprof", "Doctor", self.facility))
        response = self.client.put(self.base, {"chief_complaint": "Fever"}, format="json")
        self.assertEqual(response.status_code, 404)