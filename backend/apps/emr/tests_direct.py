"""Visits without a booking live beside OPD visits without loosening the OPD rules."""
from apps.emr import services
from apps.emr.models import Encounter
from apps.emr.selectors import encounter_for_walk_in_ticket
from apps.emr.tests import WalkInEncounterBase
from apps.core.modules import set_module_enabled


class DirectEncounterTests(WalkInEncounterBase):
    def open_er(self, patient):
        return services.open_direct_encounter(
            facility=self.facility, department=self.opd, patient=patient, encounter_type=Encounter.Type.ER)

    def test_opd_visit_cannot_be_reassigned_or_closed_directly(self):
        encounter = encounter_for_walk_in_ticket(self.issue(self.sita).pk)
        for change in (lambda: services.assign_practitioner(encounter.pk, practitioner=self.doctor),
                       lambda: services.close_direct_encounter(encounter.pk)):
            with self.assertRaisesRegex(services.EncounterError, "OPD visit"):
                change()

    def test_each_type_has_its_own_number_series(self):
        opd, er = encounter_for_walk_in_ticket(self.issue(self.sita).pk), self.open_er(self.ram)
        self.assertEqual((opd.number[:3], opd.number[-7:]), ("OP-", "0000001"))
        self.assertEqual((er.number[:3], er.number[-7:]), ("ER-", "0000001"))

    def test_nobody_writes_the_note_until_a_doctor_takes_the_visit(self):
        er = self.open_er(self.ram)
        with self.assertRaises(services.EncounterError):
            services.save_note_draft(er.pk, practitioner_id=self.doctor.pk, fields={"plan": "x"})
        first = services.assign_practitioner(er.pk, practitioner=self.doctor).consultation_started_at
        services.save_note_draft(er.pk, practitioner_id=self.doctor.pk, fields={"plan": "x"})
        self.assertEqual(services.assign_practitioner(er.pk, practitioner=self.doctor).consultation_started_at, first)
        self.assertEqual(services.close_direct_encounter(er.pk).status, "completed")
        with self.assertRaises(services.EncounterError):
            services.close_direct_encounter(er.pk)

    def test_needs_the_emr_module(self):
        set_module_enabled(self.facility, "emr", False)
        with self.assertRaisesRegex(services.EncounterError, "EMR module"):
            self.open_er(self.ram)
