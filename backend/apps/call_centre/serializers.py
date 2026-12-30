import re

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.identity.models import User
from apps.patients.models import Patient
from apps.patients.normalize import normalize_contact

from .models import Enquiry, EnquiryEvent

OUTCOMES = [choice for choice in Enquiry.Outcome.choices if choice[0] != Enquiry.Outcome.BOOKED]


class PatientData(serializers.Serializer):
    """The least that identifies a person on the phone."""

    id = serializers.UUIDField()
    uhid = serializers.CharField()
    name = serializers.CharField()


class FoundPatientData(PatientData):
    phone_ending = serializers.SerializerMethodField()

    def get_phone_ending(self, patient) -> str:
        contacts = [row for row in patient.contacts.all() if row.is_current and row.kind in ("mobile", "landline")]
        contacts.sort(key=lambda row: not row.is_primary)
        return contacts[0].value_normalized[-3:] if contacts else ""


class PersonData(serializers.ModelSerializer):
    name = serializers.CharField(source="staff_profile.full_name")

    class Meta:
        model = User
        fields = ("id", "name")


class EnquiryEventData(serializers.ModelSerializer):
    by = serializers.CharField(source="created_by.staff_profile.full_name")
    assigned_to = serializers.CharField(source="assigned_to.staff_profile.full_name", default="")

    class Meta:
        model = EnquiryEvent
        fields = ("id", "kind", "note", "assigned_to", "follow_up_on", "outcome", "created_at", "by")


class BookedData(serializers.Serializer):
    id = serializers.IntegerField()
    doctor = serializers.CharField(source="practitioner.staff.full_name")
    department = serializers.CharField(source="slot.department.name")
    start_at = serializers.DateTimeField(source="slot.start_at")
    status = serializers.CharField()


class EnquiryData(serializers.ModelSerializer):
    patient = serializers.SerializerMethodField()
    assigned_to = PersonData(allow_null=True)
    logged_by = serializers.CharField(source="created_by.staff_profile.full_name")
    appointment = BookedData(allow_null=True)

    class Meta:
        model = Enquiry
        fields = ("id", "number", "status", "caller_name", "caller_phone", "relation", "purpose", "notes", "patient",
                  "assigned_to", "follow_up_on", "outcome", "appointment", "closed_at", "version", "created_at", "logged_by")

    @extend_schema_field(PatientData(allow_null=True))
    def get_patient(self, enquiry):
        patient = enquiry.patient
        if patient is None:
            return None
        return PatientData(patient.merged_into if patient.status == Patient.Status.MERGED else patient).data


class EnquiryDetailData(EnquiryData):
    events = EnquiryEventData(many=True)

    class Meta(EnquiryData.Meta):
        fields = (*EnquiryData.Meta.fields, "events")


class EnquiryQuery(serializers.Serializer):
    status = serializers.ChoiceField(choices=Enquiry.Status.choices, required=False)
    due = serializers.ChoiceField(choices=[("overdue", "Overdue"), ("today", "Due today or earlier")], required=False)
    mine = serializers.BooleanField(default=False)
    search = serializers.CharField(max_length=60, required=False)


class NextStep(serializers.Serializer):
    outcome = serializers.ChoiceField(choices=OUTCOMES, allow_blank=True, default="")
    follow_up_on = serializers.DateField(allow_null=True, default=None)


class LogInput(NextStep):
    caller_name = serializers.CharField(max_length=120)
    caller_phone = serializers.CharField(max_length=20, allow_blank=True, default="")
    relation = serializers.ChoiceField(choices=Enquiry.Relation.choices, default=Enquiry.Relation.SELF)
    purpose = serializers.ChoiceField(choices=Enquiry.Purpose.choices)
    notes = serializers.CharField(max_length=500, allow_blank=True, default="")
    patient_id = serializers.UUIDField(allow_null=True, default=None)
    assigned_to_id = serializers.IntegerField(allow_null=True, default=None)

    def validate_caller_phone(self, value):
        if not value:
            return value
        digits = normalize_contact("mobile", value)
        if not re.fullmatch(r"\+?[0-9]{7,15}", digits):
            raise serializers.ValidationError("Enter a phone number of 7 to 15 digits.")
        return digits


class VersionInput(serializers.Serializer):
    expected_version = serializers.IntegerField(min_value=1)


class CallInput(VersionInput, NextStep):
    reached = serializers.BooleanField()
    note = serializers.CharField(max_length=500, allow_blank=True, default="")


class AssignInput(VersionInput):
    assigned_to_id = serializers.IntegerField(allow_null=True)


class LinkPatientInput(VersionInput):
    patient_id = serializers.UUIDField()


class BookInput(VersionInput):
    slot_id = serializers.IntegerField(min_value=1)


class PatientQuery(serializers.Serializer):
    q = serializers.CharField(max_length=80)


class AvailabilityQuery(serializers.Serializer):
    date = serializers.DateField()
    department_id = serializers.IntegerField(min_value=1, required=False)


class SessionData(serializers.Serializer):
    start = serializers.TimeField()
    end = serializers.TimeField()
    walk_in = serializers.BooleanField()
    room = serializers.CharField()


class AvailabilityData(serializers.Serializer):
    practitioner_id = serializers.IntegerField()
    doctor = serializers.CharField()
    specialty = serializers.CharField()
    department_id = serializers.IntegerField()
    department = serializers.CharField()
    sessions = SessionData(many=True)
    free_slots = serializers.IntegerField()
    next_free_at = serializers.DateTimeField(allow_null=True)
    is_away = serializers.BooleanField()
