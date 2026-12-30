from django.utils import timezone
from rest_framework import serializers

from apps.core.models import Department
from apps.emr.serializers import person_name
from apps.patients.models import Patient

from .models import (
    LEVELS, AdmissionRequest, Disposition, DoctorAssignment, EmergencySettings, EmergencyVisit,
    MedicoLegalAddendum, MedicoLegalCase, MedicoLegalVersion, TriageAssessment,
)

TARGET_FIELDS = [f"target_minutes_{level}" for level in LEVELS]


class RecordedBySerializer(serializers.ModelSerializer):
    recorded_by_name = serializers.SerializerMethodField()

    def get_recorded_by_name(self, row) -> str:
        return person_name(row.created_by)


# ---------------------------------------------------------------- setup

class DepartmentOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Department
        fields = ["id", "code", "name"]


class EmergencySettingsSerializer(serializers.ModelSerializer):
    """`configured` is false until the hospital has chosen its emergency department."""

    configured = serializers.BooleanField()
    department = DepartmentOptionSerializer(allow_null=True)
    departments = DepartmentOptionSerializer(many=True)

    class Meta:
        model = EmergencySettings
        fields = ["configured", "department", *TARGET_FIELDS, "departments"]


class EmergencySettingsInputSerializer(serializers.Serializer):
    department_id = serializers.IntegerField(min_value=1)

    def get_fields(self):
        fields = super().get_fields()
        for name in TARGET_FIELDS:
            fields[name] = serializers.IntegerField(min_value=0, max_value=1440, allow_null=True)
        return fields


class BedSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    name = serializers.CharField(allow_blank=True)
    is_active = serializers.BooleanField()
    occupied = serializers.BooleanField()
    since = serializers.DateTimeField(allow_null=True)
    visit_id = serializers.UUIDField(allow_null=True)
    visit_number = serializers.CharField(allow_blank=True)
    patient_name = serializers.CharField(allow_blank=True)


class BedInputSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=20)
    name = serializers.CharField(max_length=100, allow_blank=True, required=False)
    is_active = serializers.BooleanField(required=False)


# ---------------------------------------------------------------- arrival and board

class NewPatientSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    sex = serializers.ChoiceField(choices=Patient.Sex.choices)
    dob = serializers.DateField()
    dob_is_estimated = serializers.BooleanField(default=False)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)

    def validate_dob(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("Date of birth cannot be in the future.")
        return value

    def validate(self, attrs):
        phone = attrs.pop("phone", "").strip()
        if phone:
            attrs["contacts"] = [{"kind": "mobile", "value": phone, "belongs_to": "self", "is_primary": True}]
        return attrs


class UnknownPatientSerializer(serializers.Serializer):
    sex = serializers.ChoiceField(choices=Patient.Sex.choices)
    estimated_age = serializers.IntegerField(min_value=0, max_value=120, required=False, allow_null=True)


class RegisterVisitSerializer(serializers.Serializer):
    """Send exactly one of patient_id (on file), new_patient or unknown."""

    patient_id = serializers.UUIDField(required=False)
    new_patient = NewPatientSerializer(required=False)
    unknown = UnknownPatientSerializer(required=False)
    complaint = serializers.CharField(max_length=300)
    arrival_mode = serializers.ChoiceField(
        choices=EmergencyVisit.ArrivalMode.choices, default=EmergencyVisit.ArrivalMode.WALK_IN)
    brought_by = serializers.CharField(max_length=200, allow_blank=True, default="")
    identifying_marks = serializers.CharField(max_length=500, allow_blank=True, default="")

    def validate(self, attrs):
        if sum(name in attrs for name in ("patient_id", "new_patient", "unknown")) != 1:
            raise serializers.ValidationError("Choose a patient on file, a new patient, or an unknown patient.")
        return attrs


class RegisteredVisitSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField(source="encounter.number")
    patient_uhid = serializers.CharField(source="patient.uhid")
    patient_name = serializers.CharField(source="patient.name")
    arrived_at = serializers.DateTimeField()


class VisitPatientSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    uhid = serializers.CharField()
    name = serializers.CharField()
    sex = serializers.CharField()
    dob = serializers.DateField(allow_null=True)
    dob_is_estimated = serializers.BooleanField()
    status = serializers.ChoiceField(choices=Patient.Status.choices)


class VisitBedSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    since = serializers.DateTimeField()


class VisitRowSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    encounter_id = serializers.IntegerField()
    number = serializers.CharField()
    status = serializers.ChoiceField(choices=EmergencyVisit.Status.choices)
    patient = VisitPatientSerializer()
    is_unknown = serializers.BooleanField()
    complaint = serializers.CharField()
    arrival_mode = serializers.ChoiceField(choices=EmergencyVisit.ArrivalMode.choices)
    arrived_at = serializers.DateTimeField()
    seen_at = serializers.DateTimeField(allow_null=True)
    closed_at = serializers.DateTimeField(allow_null=True)
    level = serializers.IntegerField(allow_null=True)
    target_minutes = serializers.IntegerField(allow_null=True)
    due_at = serializers.DateTimeField(allow_null=True)
    waiting_seconds = serializers.IntegerField()
    breached = serializers.BooleanField()
    doctor_id = serializers.IntegerField(allow_null=True)
    doctor_name = serializers.CharField(allow_blank=True)
    bed = VisitBedSerializer(allow_null=True)


class BoardSerializer(serializers.Serializer):
    now = serializers.DateTimeField()
    visits = VisitRowSerializer(many=True)
    hidden_count = serializers.IntegerField()
    counts = serializers.DictField(child=serializers.IntegerField())
    untriaged = serializers.IntegerField()
    breached = serializers.IntegerField()


class VisitListQuerySerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=EmergencyVisit.Status.choices, required=False)
    search = serializers.CharField(max_length=40, required=False, allow_blank=True)


# ---------------------------------------------------------------- one visit

class TriageSerializer(RecordedBySerializer):
    class Meta:
        model = TriageAssessment
        fields = ["id", "level", "note", "assessed_at", "recorded_by_name"]


class TriageInputSerializer(serializers.Serializer):
    level = serializers.IntegerField(min_value=1, max_value=5)
    note = serializers.CharField(max_length=500, allow_blank=True, default="")


class DoctorAssignmentSerializer(serializers.ModelSerializer):
    doctor_name = serializers.CharField(source="practitioner.staff.full_name")

    class Meta:
        model = DoctorAssignment
        fields = ["id", "doctor_name", "reason", "assigned_at"]


class ReasonSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300, allow_blank=True, default="")


class CancelledVisitSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField(source="encounter.number")
    status = serializers.ChoiceField(choices=EmergencyVisit.Status.choices)


class AssignBedSerializer(serializers.Serializer):
    bed_id = serializers.UUIDField()


class DispositionSerializer(RecordedBySerializer):
    class Meta:
        model = Disposition
        fields = ["kind", "decided_at", "summary", "follow_up", "referred_to", "risks_explained", "signed_by_name",
                  "signed_by_relation", "died_at", "brought_dead", "recorded_by_name"]


class DispositionInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=Disposition.Kind.choices)
    summary = serializers.CharField(max_length=5000)
    follow_up = serializers.CharField(max_length=300, allow_blank=True, required=False)
    department_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    referred_to = serializers.CharField(max_length=200, allow_blank=True, required=False)
    risks_explained = serializers.BooleanField(required=False)
    signed_by_name = serializers.CharField(max_length=200, allow_blank=True, required=False)
    signed_by_relation = serializers.CharField(max_length=60, allow_blank=True, required=False)
    died_at = serializers.DateTimeField(required=False, allow_null=True)
    brought_dead = serializers.BooleanField(required=False)


class AdmissionRequestSerializer(serializers.ModelSerializer):
    visit_number = serializers.CharField(source="visit.encounter.number")
    patient_name = serializers.CharField(source="visit.patient.name")
    patient_uhid = serializers.CharField(source="visit.patient.uhid")
    department_name = serializers.CharField(source="department.name")
    requested_by_name = serializers.CharField(source="requested_by.staff.full_name")
    admission_number = serializers.SerializerMethodField()

    class Meta:
        model = AdmissionRequest
        fields = ["id", "visit_id", "visit_number", "patient_name", "patient_uhid", "department_name", "reason", "status",
                  "requested_by_name", "requested_at", "accepted_at", "admission_number", "cancelled_at", "cancel_reason"]

    def get_admission_number(self, row) -> str:
        if row.status != AdmissionRequest.Status.ACCEPTED:
            return ""
        return row.admissions.exclude(status="cancelled").values_list("encounter__number", flat=True).first() or ""


class VisitDetailSerializer(VisitRowSerializer):
    brought_by = serializers.CharField(allow_blank=True)
    identifying_marks = serializers.CharField(allow_blank=True)
    is_my_patient = serializers.BooleanField()
    cancel_reason = serializers.CharField(allow_blank=True)
    triage_history = TriageSerializer(many=True)
    doctor_history = DoctorAssignmentSerializer(many=True)
    disposition = DispositionSerializer(allow_null=True)
    admission_request = AdmissionRequestSerializer(allow_null=True)


# ---------------------------------------------------------------- medico-legal

CASE_FIELDS = ["incident_type", "incident_at", "incident_place", "description", "injuries", "brought_by",
               "police_informed_at", "police_station", "police_officer", "police_reference"]


class MedicoLegalVersionSerializer(RecordedBySerializer):
    class Meta:
        model = MedicoLegalVersion
        fields = ["version", *CASE_FIELDS, "created_at", "recorded_by_name"]


class MedicoLegalAddendumSerializer(RecordedBySerializer):
    class Meta:
        model = MedicoLegalAddendum
        fields = ["id", "text", "created_at", "recorded_by_name"]


class MedicoLegalCaseSerializer(serializers.ModelSerializer):
    """`versions` is newest first: the first one is the current content."""

    versions = MedicoLegalVersionSerializer(many=True)
    addenda = MedicoLegalAddendumSerializer(many=True)
    locked_by_name = serializers.SerializerMethodField()

    class Meta:
        model = MedicoLegalCase
        fields = ["number", "version", "locked_at", "locked_by_name", "versions", "addenda"]

    def get_locked_by_name(self, case) -> str:
        return person_name(case.locked_by)


class MedicoLegalCaseEnvelopeSerializer(serializers.Serializer):
    case = MedicoLegalCaseSerializer(allow_null=True)


class MedicoLegalInputSerializer(serializers.ModelSerializer):
    """`version` is the version you loaded, 0 when starting the record."""

    version = serializers.IntegerField(min_value=0)

    class Meta:
        model = MedicoLegalVersion
        fields = ["version", *CASE_FIELDS]


class ExpectedVersionSerializer(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)


class AddendumInputSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=5000)
