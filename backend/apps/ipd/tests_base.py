"""Synthetic ward shared by the inpatient tests. Builds on the emergency hospital."""
from django.core.cache import cache

from apps.core.modules import set_module_enabled
from apps.emergency.tests_base import EmergencyBase
from apps.identity.models import PractitionerProfile
from apps.ipd import discharge, nursing, services
from apps.ipd.models import Bed, MedicationOrder

SUMMARY = {"diagnosis": "Synthetic diagnosis", "course": "Improved on treatment"}


class IpdBase(EmergencyBase):
    """Mix into TestCase or TransactionTestCase."""

    def setUp(self):
        super().setUp()
        cache.clear()  # the second nurse's password check is rate-limited
        for module in ("ipd", "nursing"):
            set_module_enabled(self.facility, module, True)
        self.nurse2 = self.staff("nurse2", "Nurse")
        self.doctor_profile, self.other_profile = (
            PractitionerProfile.objects.get(staff__user=user) for user in (self.doctor, self.other_doctor))
        self.rule = services.save_charge_rule(
            facility=self.facility, user=self.admin, unit="day_cutoff", cutoff_hour=12, move_rule="last")
        self.general, self.cabin = (self.place("bed_class", code=code, name=code.title()) for code in ("GENERAL", "CABIN"))
        self.med, self.icu = (self.place("ward", code=code, name=code) for code in ("MED", "ICU"))
        self.room = self.place("room", ward_id=self.med.pk, code="R1")
        self.icu_room = self.place("room", ward_id=self.icu.pk, code="R1")
        self.a, self.b = (self.place("bed", room_id=self.room.pk, bed_class_id=self.general.pk, code=code) for code in "AB")
        self.c = self.place("bed", room_id=self.icu_room.pk, bed_class_id=self.cabin.pk, code="C")

    def place(self, kind, **fields):
        return services.save_place(facility=self.facility, user=self.admin, kind=kind, **fields)

    def admit(self, patient=None, bed=None, **changes):
        return services.admit(**{
            "facility": self.facility, "patient": patient or self.patient(), "bed_id": (bed or self.a).pk,
            "department": self.ward, "doctor": self.doctor_profile, "diagnosis": "Fever for a week", "user": self.nurse, **changes})

    def er_request(self, patient=None):
        """An emergency visit that ended with a request for admission."""
        from apps.emergency import services as emergency
        from apps.emergency.models import AdmissionRequest
        visit = self.visit(patient)
        emergency.take_patient(facility=self.facility, visit_id=visit.pk, user=self.doctor)
        emergency.close_visit(facility=self.facility, visit_id=visit.pk, user=self.doctor, kind="admit",
                              data={"summary": "Needs a ward", "department": self.ward})
        return AdmissionRequest.objects.get(visit=visit)

    def sign(self, admission, user=None):
        user = user or self.doctor
        row = discharge.save_summary(
            facility=self.facility, admission_id=admission.pk, expected_version=0, fields=SUMMARY, user=user)
        return discharge.sign_summary(facility=self.facility, admission_id=admission.pk, expected_version=row.version, user=user)

    def leave(self, admission, kind="lama", user=None, now=None, **data):
        data = data or {"note": "Family decision", "risks_explained": True, "signed_by_name": "Relative",
                        "signed_by_relation": "Brother"}
        return discharge.discharge(
            facility=self.facility, admission_id=admission.pk, kind=kind, data=data, user=user or self.doctor, now=now)

    def order(self, admission, **changes) -> MedicationOrder:
        return nursing.order_medicine(**{
            "facility": self.facility, "admission_id": admission.pk, "user": self.doctor, "drug_name": "Synthetic medicine",
            "dose": "1 tablet", "route": "oral", "schedule": "once", **changes})

    def dose(self, order, **changes):
        return nursing.record_dose(**{
            "facility": self.facility, "order_id": order.pk, "outcome": "given", "user": self.nurse,
            "seen_records": order.doses.count(), **changes})

    def state(self, bed):
        return Bed.objects.get(pk=bed.pk).status

    def ipd(self, user, method, path, body=None, expect=200, api="ipd", **kwargs):
        response = getattr(self.client_for(user, **kwargs), method)(f"/api/v1/{api}/{path}", body, format="json")
        self.assertEqual(response.status_code, expect, getattr(response, "data", response))
        return response.data

    def ward_api(self, *args, **kwargs):
        return self.ipd(*args, api="nursing", **kwargs)
