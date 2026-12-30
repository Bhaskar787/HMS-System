from drf_spectacular.utils import extend_schema_field
from decimal import Decimal


from rest_framework import serializers

from .models import (
    VITAL_LIMITS, ClinicalNote, Diagnosis, DiagnosisCode, Encounter, NoteAddendum, Prescription, PrescriptionItem,
    Vitals,
)

def person_name(user) -> str:
    """The staff member's full name (e.g. "Dr Sunita Sharma"), else the login name."""
    if user is None:
        return ""
    staff = getattr(user, "staff_profile", None)
    return (staff.full_name if staff else "") or user.get_full_name() or user.username

class EncounterSerializer(serializers.ModelSerializer):
    """The visit folder's header. Clinical content (vitals, notes, orders) comes in later steps."""

    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    doctor_name = serializers.CharField(source="practitioner.staff.full_name", read_only=True, default="")
    department_name = serializers.CharField(source="department.name", read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    source = serializers.SerializerMethodField()
    is_my_visit = serializers.SerializerMethodField()

    class Meta:
        model = Encounter
        fields = [
            "id", "number", "encounter_type", "status",
            "patient_id", "patient_uhid", "patient_name",
            "practitioner_id", "doctor_name", "department_id", "department_name", "department_code",
            "appointment_id", "walk_in_ticket_id", "source", "is_my_visit",
            "opened_at", "consultation_started_at", "closed_at", "cancelled_at", "cancel_reason",
        ]
        read_only_fields = fields

    def get_source(self, encounter) -> str:
        if encounter.appointment_id:
            return "appointment"
        if encounter.walk_in_ticket_id:
            return "walk_in"
        return {Encounter.Type.ER: "emergency", Encounter.Type.IPD: "inpatient"}.get(encounter.encounter_type, "")


    def get_is_my_visit(self, encounter) -> bool:
        """True when the signed-in user is this visit's doctor: the screen then shows the
        note, diagnosis and prescription tools (the backend checks again on every save)."""
        mine = self.context.get("my_practitioner_id")
        return mine is not None and encounter.practitioner_id == mine  # an ER visit may have no doctor yet


class EncounterListQuerySerializer(serializers.Serializer):
    appointment = serializers.IntegerField(min_value=1, required=False)
    walk_in_ticket = serializers.IntegerField(min_value=1, required=False)
    patient = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=Encounter.Status.choices, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Give an appointment, walk_in_ticket or patient filter.")
        return attrs

class VitalsSerializer(serializers.ModelSerializer):
    """One recorded set, as shown on the visit screen."""

    bmi = serializers.DecimalField(max_digits=5, decimal_places=1, read_only=True, allow_null=True)
    recorded_by_name = serializers.SerializerMethodField()
    corrected = serializers.SerializerMethodField()

    class Meta:
        model = Vitals
        fields = [
            "id", "encounter_id", "taken_at",
            "bp_systolic", "bp_diastolic", "pulse", "respiratory_rate", "temperature_c", "spo2",
            "weight_kg", "height_cm", "bmi", "note",
            "corrects_id", "corrected", "recorded_by_name", "created_at",
        ]
        read_only_fields = fields

    def get_recorded_by_name(self, vitals) -> str:
        return person_name(vitals.created_by)

    def get_corrected(self, vitals) -> bool:
        """True when a later set replaced this one."""
        return bool(vitals.corrections.all())


def _whole(field):
    low, high = VITAL_LIMITS[field]
    return serializers.IntegerField(min_value=low, max_value=high, required=False, allow_null=True)


def _decimal(field, digits, places):
    low, high = VITAL_LIMITS[field]
    return serializers.DecimalField(max_digits=digits, decimal_places=places, min_value=Decimal(str(low)),
                                    max_value=Decimal(str(high)), required=False, allow_null=True)


class VitalsInputSerializer(serializers.Serializer):
    """What the nurse or doctor types. Every measurement is optional, but at least one is needed."""

    bp_systolic = _whole("bp_systolic")
    bp_diastolic = _whole("bp_diastolic")
    pulse = _whole("pulse")
    respiratory_rate = _whole("respiratory_rate")
    temperature_c = _decimal("temperature_c", 4, 1)
    spo2 = _whole("spo2")
    weight_kg = _decimal("weight_kg", 5, 2)
    height_cm = _decimal("height_cm", 4, 1)
    taken_at = serializers.DateTimeField(required=False)
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    corrects = serializers.IntegerField(min_value=1, required=False)



class NoteAddendumSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.staff.full_name", read_only=True)

    class Meta:
        model = NoteAddendum
        fields = ["id", "text", "author_id", "author_name", "created_at"]
        read_only_fields = fields


class ClinicalNoteSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.staff.full_name", read_only=True)
    signed_by_name = serializers.SerializerMethodField()
    addenda = NoteAddendumSerializer(many=True, read_only=True)

    class Meta:
        model = ClinicalNote
        fields = [
            "id", "encounter_id", "author_id", "author_name",
            "chief_complaint", "history", "examination", "assessment", "plan",
            "status", "version", "signed_at", "signed_by_name", "addenda", "created_at", "updated_at",
        ]
        read_only_fields = fields

    def get_signed_by_name(self, note) -> str:
        return person_name(note.signed_by)

class NoteDraftInputSerializer(serializers.Serializer):
    """Send only the sections you changed. `version` is required once the note exists."""

    chief_complaint = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    history = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    examination = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    assessment = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    plan = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    version = serializers.IntegerField(min_value=1, required=False)


class NoteSignInputSerializer(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)


class NoteAddendumInputSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=5000)

class PrescriptionItemSerializer(serializers.ModelSerializer):
    frequency_label = serializers.CharField(source="get_frequency_display", read_only=True)

    class Meta:
        model = PrescriptionItem
        fields = ["line_no", "drug_name", "strength", "form", "dose", "route", "frequency", "frequency_label",
                  "duration_days", "quantity", "instructions", "controlled"]
        read_only_fields = fields


class PrescriptionSerializer(serializers.ModelSerializer):
    prescriber_name = serializers.CharField(source="prescriber.staff.full_name", read_only=True)
    items = PrescriptionItemSerializer(many=True, read_only=True)

    class Meta:
        model = Prescription
        fields = ["id", "encounter_id", "status", "issued_at", "prescriber_id", "prescriber_name",
                  "prescriber_council", "prescriber_registration_no", "advice", "items",
                  "cancelled_at", "cancel_reason"]
        read_only_fields = fields


class PrescriptionItemInputSerializer(serializers.Serializer):
    drug_name = serializers.CharField(max_length=200)
    strength = serializers.CharField(max_length=50, required=False, allow_blank=True, default="")
    form = serializers.ChoiceField(choices=PrescriptionItem.Form.choices)
    dose = serializers.CharField(max_length=50)
    route = serializers.ChoiceField(choices=PrescriptionItem.Route.choices, default=PrescriptionItem.Route.ORAL)
    frequency = serializers.ChoiceField(choices=PrescriptionItem.Frequency.choices)
    duration_days = serializers.IntegerField(min_value=1, max_value=365)
    quantity = serializers.IntegerField(min_value=1, max_value=10000)
    instructions = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    controlled = serializers.BooleanField(default=False)


class PrescriptionInputSerializer(serializers.Serializer):
    items = PrescriptionItemInputSerializer(many=True, allow_empty=False, max_length=20)
    advice = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")


class PrescriptionCancelInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class DiagnosisCodeSerializer(serializers.ModelSerializer):
    class Meta:
        model = DiagnosisCode
        fields = ["id", "system", "code", "title", "source"]
        read_only_fields = fields


class DiagnosisCodeQuerySerializer(serializers.Serializer):
    q = serializers.CharField(min_length=2, max_length=50)
    system = serializers.ChoiceField(choices=DiagnosisCode.System.choices, default=DiagnosisCode.System.ICD10)


class DiagnosisSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.staff.full_name", read_only=True)

    class Meta:
        model = Diagnosis
        fields = ["id", "encounter_id", "code_id", "code_system", "code_value", "code_title", "text", "is_primary",
                  "status", "author_id", "author_name", "created_at", "removed_at", "removed_reason"]
        read_only_fields = fields


class DiagnosisInputSerializer(serializers.Serializer):
    code_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    text = serializers.CharField(max_length=500, required=False, allow_blank=True, default="")
    is_primary = serializers.BooleanField(default=False)


class DiagnosisRemoveInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class HistoryQuerySerializer(serializers.Serializer):
    patient = serializers.UUIDField()
    before = serializers.IntegerField(min_value=1, required=False)
    limit = serializers.IntegerField(min_value=1, max_value=50, default=20)


class HistoryVitalsSerializer(serializers.Serializer):
    taken_at = serializers.DateTimeField()
    bp_systolic = serializers.IntegerField(allow_null=True)
    bp_diastolic = serializers.IntegerField(allow_null=True)
    pulse = serializers.IntegerField(allow_null=True)
    temperature_c = serializers.DecimalField(max_digits=4, decimal_places=1, allow_null=True)
    spo2 = serializers.IntegerField(allow_null=True)
    weight_kg = serializers.DecimalField(max_digits=5, decimal_places=1, allow_null=True)


class HistoryVisitSerializer(serializers.ModelSerializer):
    """One past visit, summarised for the history list. Open a visit for the full detail."""

    doctor_name = serializers.CharField(source="practitioner.staff.full_name", read_only=True, default="")
    department_name = serializers.CharField(source="department.name", read_only=True)
    chief_complaint = serializers.SerializerMethodField()
    note_status = serializers.SerializerMethodField()
    diagnoses = serializers.SerializerMethodField()
    latest_vitals = serializers.SerializerMethodField()
    medicines = serializers.SerializerMethodField()

    class Meta:
        model = Encounter
        fields = ["id", "number", "status", "opened_at", "closed_at", "doctor_name", "department_name",
                  "chief_complaint", "note_status", "diagnoses", "latest_vitals", "medicines"]
        read_only_fields = fields

    @staticmethod
    def _note(visit):
        try:
            return visit.note
        except ClinicalNote.DoesNotExist:
            return None

    def get_chief_complaint(self, visit) -> str:
        note = self._note(visit)
        return note.chief_complaint if note else ""

    def get_note_status(self, visit) -> str:
        note = self._note(visit)
        return note.status if note else "none"

    def get_diagnoses(self, visit) -> list:
        return [
            {"code": d.code_value, "title": d.code_title, "text": d.text, "is_primary": d.is_primary}
            for d in sorted(visit.current_diagnoses, key=lambda d: (not d.is_primary, d.created_at))
        ]

    @extend_schema_field(HistoryVitalsSerializer)
    def get_latest_vitals(self, visit):
        if not visit.current_vitals:
            return None
        v = visit.current_vitals[0]
        return {"taken_at": v.taken_at, "bp_systolic": v.bp_systolic, "bp_diastolic": v.bp_diastolic,
                "pulse": v.pulse, "temperature_c": v.temperature_c, "spo2": v.spo2, "weight_kg": v.weight_kg}

    def get_medicines(self, visit) -> list:
        return [
            {"drug_name": i.drug_name, "strength": i.strength, "dose": i.dose, "frequency": i.frequency,
             "duration_days": i.duration_days}
            for rx in visit.issued_prescriptions for i in rx.items.all()
        ]
