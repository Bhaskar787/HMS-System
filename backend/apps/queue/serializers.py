from rest_framework import serializers

from .models import WalkInTicket


class IssueTicketSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    practitioner_id = serializers.IntegerField(min_value=1)
    priority_reason = serializers.ChoiceField(
        choices=WalkInTicket.Priority.choices, required=False, allow_blank=True, default="",
        help_text="elderly, disabled or pregnant: goes to the front of the waiting line",
    )
    payment_reference = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")


class NextSessionQuerySerializer(serializers.Serializer):
    practitioner_id = serializers.IntegerField(min_value=1)


class NextSessionSerializer(serializers.Serializer):
    """What the desk sees before issuing: which session, how many tickets are left."""

    practitioner_id = serializers.IntegerField(source="schedule.practitioner_id")
    doctor_name = serializers.CharField(source="schedule.practitioner.staff.full_name")
    department_name = serializers.CharField(source="schedule.department.name")
    session_date = serializers.DateField(source="day")
    session_start = serializers.DateTimeField(source="start_at")
    session_end = serializers.DateTimeField(source="end_at")
    last_ticket_before = serializers.DateTimeField(source="cutoff_at")
    room = serializers.CharField(source="schedule.room")
    minutes_per_patient = serializers.IntegerField(source="schedule.slot_minutes")
    capacity = serializers.IntegerField()
    issued = serializers.IntegerField(source="used")
    tickets_left = serializers.IntegerField()
    next_token = serializers.SerializerMethodField()
    approx_time = serializers.SerializerMethodField()

    def get_next_token(self, opening):
        return f"W-{opening.next_token_number:03d}"

    def get_approx_time(self, opening):
        return serializers.DateTimeField().to_representation(opening.approx_time(self.context["now"]))


class WalkInTicketSerializer(serializers.ModelSerializer):
    token = serializers.CharField(read_only=True)
    practitioner_id = serializers.IntegerField(read_only=True)
    doctor_name = serializers.CharField(source="practitioner.staff.full_name", read_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    patient_id = serializers.UUIDField(read_only=True)
    uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    issued_by = serializers.CharField(source="created_by.username", read_only=True, default=None)

    class Meta:
        model = WalkInTicket
        fields = [
            "id", "token", "token_number", "status", "session_date", "session_start_at", "session_end_at",
            "approx_time", "room", "practitioner_id", "doctor_name", "department_name",
            "patient_id", "uhid", "patient_name", "priority_reason", "fee_npr", "payment_reference",
            "public_code", "arrived_at", "issued_by", "created_at",
        ]
        read_only_fields = fields