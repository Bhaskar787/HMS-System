"""Synthetic theatre shared by the OT tests. Builds on the inpatient ward."""
from datetime import timedelta

from django.utils import timezone

from apps.core.modules import set_module_enabled
from apps.identity.models import PractitionerProfile
from apps.ipd.tests_base import IpdBase
from apps.ot import services
from apps.ot.models import ChecklistLine, Operation
from apps.patients.models import Patient

STAGES = ("pre_op", "sign_in", "time_out", "sign_out")
NOTE = {"performed": "Synthetic operation", "findings": "As expected"}


class OtBase(IpdBase):
    """Mix into TestCase or TransactionTestCase."""

    def setUp(self):
        super().setUp()
        set_module_enabled(self.facility, "ot", True)
        self.third_doctor = self.staff("doctor3", "Doctor")
        self.third_profile = PractitionerProfile.objects.get(staff__user=self.third_doctor)
        self.now = timezone.now()
        services.save_charge_rule(facility=self.facility, user=self.admin, block_minutes=30)
        self.t1, self.t2 = (self.setup("theatre", code=code, name=f"Theatre {code}") for code in ("T1", "T2"))
        self.procedure = self.setup("procedure", code="SYN1", name="Synthetic procedure")
        self.lines = {stage: self.setup("checklist_line", stage=stage, label=f"Synthetic {stage} line") for stage in STAGES}

    def setup(self, kind, **fields):
        return services.save_setup(facility=self.facility, user=self.admin, kind=kind, **fields)

    def at(self, hours):
        return self.now + timedelta(hours=hours)

    def default_patient(self):
        """The same synthetic person every time: registering them twice is refused as a duplicate."""
        return Patient.objects.filter(registered_facility=self.facility, name="Test Example Rai").first() or self.patient()

    def book(self, patient=None, start=0, end=2, **changes) -> Operation:
        return services.book(**{
            "facility": self.facility, "patient": patient or self.default_patient(), "department": self.ward,
            "procedure_id": self.procedure.pk, "side": "left", "urgency": "elective", "anaesthesia": "general",
            "theatre_id": self.t1.pk, "surgeon": self.doctor_profile, "anaesthetist": self.other_profile,
            "starts_at": self.at(start), "ends_at": self.at(end), "user": self.nurse, **changes})

    def one(self, operation, user=None):
        return {"facility": self.facility, "operation_id": operation.pk, "user": user or self.nurse}

    def change(self, operation, **changes):
        return services.change_booking(**{**self.one(operation), "reason": "Synthetic reason", **changes})

    def consent(self, operation, **changes):
        return services.record_consent(**{
            **self.one(operation), "kind": "given", "doctor": self.doctor_profile, "given_by": "Synthetic signer",
            "relation": "self", "covers_anaesthesia": True, **changes})

    def answers(self, stage, answer="yes", note=""):
        return [{"line_id": line.pk, "answer": answer, "note": note}
                for line in ChecklistLine.objects.filter(facility=self.facility, stage=stage, is_active=True)]

    def confirm(self, operation, stage, user=None, **changes):
        return services.confirm_stage(**{**self.one(operation, user), "stage": stage, "answers": self.answers(stage), **changes})

    def bring_to(self, operation, stage):
        """Consent, then every checklist up to and including this one."""
        self.consent(operation)
        for each in STAGES[:STAGES.index(stage) + 1]:
            operation = self.confirm(operation, each)
        return operation

    def recovering(self, operation=None):
        operation = self.bring_to(operation or self.book(), "sign_out")
        return services.leave_theatre(**self.one(operation))

    def finish(self, operation, destination="home", **changes):
        return services.return_patient(**{
            **self.one(operation), "destination": destination, "condition": "Awake", "handed_to": "Ward nurse", **changes})

    def implant(self, operation, **changes):
        return services.record_implant(**{
            **self.one(operation), "name": "Synthetic plate", "batch_no": "SYN-B1", "body_site": "Left arm", **changes})

    def sign_note(self, operation, user=None):
        user = user or self.doctor
        note = services.save_note(**self.one(operation, user), expected_version=0, fields=NOTE)
        return services.sign_note(**self.one(operation, user), expected_version=note.version)

    def ot(self, *args, **kwargs):
        return self.ipd(*args, api="ot", **kwargs)
