"""EMR: vitals are recorded on an open visit, never edited, and corrected by a
new set that points at the wrong one."""

import datetime as dt
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework.test import APIClient

from apps.core.models import SecurityAuditEvent
from apps.core.modules import set_module_enabled
from apps.emr import services as emr
from apps.emr.models import Vitals
from apps.emr.selectors import encounter_for_walk_in_ticket, latest_vitals, vitals_for_encounter
from apps.emr.tests import WalkInEncounterBase
from apps.queue import services as queue
from apps.queue.tests import make_staff


class VitalsServiceTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.ticket = self.issue(self.sita)                     # arrives tomorrow 10:00
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)
        self.now = self.at(self.day, 10, 10)

    def record(self, now=None, **values):
        return emr.record_vitals(self.encounter.pk, values=values, now=now or self.now)

    def test_record_a_full_set_and_bmi(self):
        vitals = self.record(bp_systolic=130, bp_diastolic=85, pulse=88, respiratory_rate=18,
                             temperature_c=Decimal("38.2"), spo2=97, weight_kg=Decimal("70"), height_cm=Decimal("170"))
        self.assertEqual(vitals.taken_at, self.now)
        self.assertEqual(vitals.bmi, Decimal("24.2"))            # 70 / 1.7 squared
        self.assertEqual(latest_vitals(self.encounter.pk).pk, vitals.pk)

    def test_one_value_is_enough_and_none_is_refused(self):
        self.assertEqual(self.record(pulse=72).pulse, 72)
        with self.assertRaisesRegex(emr.EncounterError, "at least one"):
            self.record()

    def test_blood_pressure_needs_both_numbers_in_order(self):
        with self.assertRaisesRegex(emr.EncounterError, "both numbers"):
            self.record(bp_systolic=120)
        with self.assertRaisesRegex(emr.EncounterError, "smaller"):
            self.record(bp_systolic=80, bp_diastolic=120)

    def test_typing_mistakes_are_caught(self):
        with self.assertRaisesRegex(emr.EncounterError, "temperature_c 382 looks wrong"):
            self.record(temperature_c=Decimal("382"))
        with self.assertRaisesRegex(emr.EncounterError, "pulse"):
            self.record(pulse=7)

    def test_correction_is_a_new_set_and_history_is_kept(self):
        wrong = self.record(temperature_c=Decimal("39.8"))
        right = emr.record_vitals(self.encounter.pk, values={"temperature_c": Decimal("38.9")},
                                  corrects_id=wrong.pk, now=self.now)
        self.assertEqual(right.corrects_id, wrong.pk)
        self.assertEqual(latest_vitals(self.encounter.pk).pk, right.pk)
        self.assertEqual([v.pk for v in vitals_for_encounter(self.encounter.pk)], [right.pk, wrong.pk])
        wrong.refresh_from_db()
        self.assertEqual(wrong.temperature_c, Decimal("39.8"))  # the original is never changed
        with self.assertRaisesRegex(emr.EncounterError, "already corrected"):
            emr.record_vitals(self.encounter.pk, values={"pulse": 80}, corrects_id=wrong.pk, now=self.now)

    def test_correction_must_belong_to_the_same_visit(self):
        other_ticket = self.issue(self.ram)
        other = emr.record_vitals(encounter_for_walk_in_ticket(other_ticket.pk).pk, values={"pulse": 70}, now=self.now)
        with self.assertRaisesRegex(emr.EncounterError, "another visit"):
            emr.record_vitals(self.encounter.pk, values={"pulse": 75}, corrects_id=other.pk, now=self.now)

    def test_time_must_be_within_the_visit(self):
        with self.assertRaisesRegex(emr.EncounterError, "future"):
            emr.record_vitals(self.encounter.pk, values={"pulse": 70}, taken_at=self.now + dt.timedelta(hours=1),
                              now=self.now)
        with self.assertRaisesRegex(emr.EncounterError, "before the patient arrived"):
            emr.record_vitals(self.encounter.pk, values={"pulse": 70}, taken_at=self.at(self.day, 8), now=self.now)

    def test_closed_visit_takes_no_new_vitals(self):
        queue.call_next(self.doctor.pk, self.facility, now=self.at(self.day, 11), scope=self.doctor_scope)
        queue.start_consultation(self.ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 1), scope=self.doctor_scope)
        self.assertEqual(self.record(now=self.at(self.day, 11, 2), pulse=80).pulse, 80)   # during consultation: allowed
        queue.complete(self.ticket.pk, self.doctor.pk, now=self.at(self.day, 11, 10), scope=self.doctor_scope)
        with self.assertRaisesRegex(emr.EncounterError, "open visit"):
            self.record(now=self.at(self.day, 11, 20), pulse=80)

    def test_database_rejects_impossible_values(self):
        with self.assertRaises(IntegrityError), transaction.atomic():
            Vitals.objects.create(encounter=self.encounter, taken_at=self.now, pulse=900)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Vitals.objects.create(encounter=self.encounter, taken_at=self.now)             # nothing measured


class VitalsApiTests(WalkInEncounterBase):
    def setUp(self):
        super().setUp()
        self.ticket = self.issue(self.sita)
        self.encounter = encounter_for_walk_in_ticket(self.ticket.pk)
        # The test session is tomorrow; move the arrival into the past so "now" is inside the visit.
        type(self.encounter).objects.filter(pk=self.encounter.pk).update(opened_at=timezone.now() - dt.timedelta(hours=1))
        self.url = f"/api/v1/emr/encounters/{self.encounter.pk}/vitals/"
        self.client = APIClient()
        self.client.credentials(HTTP_X_FACILITY_CODE=self.facility.code)

    def login(self, role):
        user = make_staff(f"vitals-{role.lower().replace(' ', '-')}", role, self.facility)
        self.client.force_authenticate(user)
        return user

    def test_doctor_records_and_reads_vitals(self):
        doctor = self.doctor.staff.user
        self.client.force_authenticate(doctor)
        response = self.client.post(self.url, {"bp_systolic": 128, "bp_diastolic": 82, "temperature_c": "37.6"},
                                    format="json")
        self.assertEqual(response.status_code, 201, response.content)
        vitals = Vitals.objects.get(pk=response.data["id"])
        self.assertEqual(vitals.created_by_id, doctor.pk)
        listed = self.client.get(self.url)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.data[0]["temperature_c"], "37.6")
        self.assertTrue(SecurityAuditEvent.objects.filter(action="emr.vitals.recorded").exists())
        self.assertTrue(SecurityAuditEvent.objects.filter(action="emr.vitals.viewed").exists())

    def test_nurse_without_explicit_treatment_assignment_cannot_access_vitals(self):
        self.login("Nurse")
        self.assertEqual(self.client.get(self.url).status_code, 404)
        self.assertEqual(self.client.post(self.url, {"pulse": 80}, format="json").status_code, 403)
        set_module_enabled(self.facility, "nursing", True)
        self.assertEqual(self.client.post(self.url, {"pulse": 80}, format="json").status_code, 404)

    def test_front_office_cannot_record_or_read(self):
        self.login("Front office")
        self.assertEqual(self.client.post(self.url, {"pulse": 80}, format="json").status_code, 403)
        self.assertEqual(self.client.get(self.url).status_code, 403)

    def test_bad_values_and_closed_visit(self):
        self.client.force_authenticate(self.doctor.staff.user)
        self.assertEqual(self.client.post(self.url, {"temperature_c": "382"}, format="json").status_code, 400)
        self.assertEqual(self.client.post(self.url, {"bp_systolic": 120}, format="json").status_code, 409)
        queue.cancel(self.ticket.pk, "Left")
        self.assertEqual(self.client.post(self.url, {"pulse": 80}, format="json").status_code, 409)

    def test_restricted_patient_is_hidden(self):
        self.sita.__class__.objects.filter(pk=self.sita.pk).update(is_restricted=True)
        self.client.force_authenticate(self.doctor.staff.user)
        self.assertEqual(self.client.post(self.url, {"pulse": 80}, format="json").status_code, 404)