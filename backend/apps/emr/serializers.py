from rest_framework import serializers

from .models import Encounter


class EncounterSerializer(serializers.ModelSerializer):
    """The visit folder's header. Clinical content (vitals, notes, orders) comes in later steps."""

    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    doctor_name = serializers.CharField(source="practitioner.staff.full_name", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    source = serializers.SerializerMethodField()

    class Meta:
        model = Encounter
        fields = [
            "id", "number", "encounter_type", "status",
            "patient_id", "patient_uhid", "patient_name",
            "practitioner_id", "doctor_name", "department_id", "department_name",
            "appointment_id", "walk_in_ticket_id", "source",
            "opened_at", "consultation_started_at", "closed_at", "cancelled_at", "cancel_reason",
        ]
        read_only_fields = fields

    def get_source(self, encounter) -> str:
        if encounter.appointment_id:
            return "appointment"
        if encounter.walk_in_ticket_id:
            return "walk_in"
        return ""


class EncounterListQuerySerializer(serializers.Serializer):
    appointment = serializers.IntegerField(min_value=1, required=False)
    walk_in_ticket = serializers.IntegerField(min_value=1, required=False)
    patient = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=Encounter.Status.choices, required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Give an appointment, walk_in_ticket or patient filter.")
        return attrs