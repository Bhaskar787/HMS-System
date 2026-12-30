from rest_framework import serializers

from .models import DisplayBoard, WalkInTicket


class IssueTicketSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    practitioner_id = serializers.IntegerField(min_value=1)
    department_id = serializers.IntegerField(min_value=1, required=False)
    priority_reason = serializers.ChoiceField(
        choices=WalkInTicket.Priority.choices, required=False, allow_blank=True, default="",
        help_text="elderly, disabled or pregnant: goes to the front of the waiting line",
    )
    payment_reference = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")


class NextSessionQuerySerializer(serializers.Serializer):
    practitioner_id = serializers.IntegerField(min_value=1)
    department_id = serializers.IntegerField(min_value=1, required=False)


class WalkInPractitionerSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    designation = serializers.CharField(allow_blank=True)
    specialty = serializers.CharField(allow_blank=True)
    department_id = serializers.IntegerField()
    department_name = serializers.CharField()


class WalkInDepartmentSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    code = serializers.CharField()
    name = serializers.CharField()
    practitioner_count = serializers.IntegerField()


class WalkInDiscoverySerializer(serializers.Serializer):
    configured_department_count = serializers.IntegerField()
    departments = WalkInDepartmentSerializer(many=True)
    practitioners = WalkInPractitionerSerializer(many=True)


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

    def get_next_token(self, opening) -> str:
        return f"W-{opening.next_token_number:03d}"

    def get_approx_time(self, opening) -> str:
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


class CancelTicketSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200)


class TicketListQuerySerializer(serializers.Serializer):
    date = serializers.DateField(required=False, help_text="Session date; default today")
    practitioner_id = serializers.IntegerField(required=False, min_value=1)
    status = serializers.ChoiceField(choices=WalkInTicket.Status.choices, required=False)
    patient_q = serializers.CharField(required=False, allow_blank=True, help_text="Part of a name or UHID")


class QueueSummaryQuerySerializer(serializers.Serializer):
    date = serializers.DateField(required=False)


class QueueCountsSerializer(serializers.Serializer):
    total = serializers.IntegerField()
    issued = serializers.IntegerField()
    waiting = serializers.IntegerField()
    called = serializers.IntegerField()
    in_consultation = serializers.IntegerField()
    completed = serializers.IntegerField()
    cancelled = serializers.IntegerField()
    no_show = serializers.IntegerField()


class QueueSummaryRowSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    name = serializers.CharField()
    counts = QueueCountsSerializer()


class QueueSummarySerializer(serializers.Serializer):
    date = serializers.DateField()
    counts = QueueCountsSerializer()
    departments = QueueSummaryRowSerializer(many=True)
    practitioners = QueueSummaryRowSerializer(many=True)


def _local_hhmm(value):
    from django.utils import timezone

    return timezone.localtime(value).strftime("%H:%M")


class TicketPrintSerializer(serializers.ModelSerializer):
    """Exactly what the printed ticket shows (decision 13). The frontend draws it,
    prints it, and turns public_code into a QR code later."""

    hospital = serializers.CharField(source="facility.name")
    token = serializers.CharField()
    doctor_name = serializers.CharField(source="practitioner.staff.full_name")
    department_name = serializers.CharField(source="department.name")
    session_time = serializers.SerializerMethodField()
    approx_time = serializers.SerializerMethodField()
    uhid = serializers.CharField(source="patient.uhid")
    patient_name = serializers.CharField(source="patient.name")
    priority = serializers.CharField(source="get_priority_reason_display")
    payment = serializers.SerializerMethodField()
    issued_at = serializers.SerializerMethodField()
    note = serializers.SerializerMethodField()

    class Meta:
        model = WalkInTicket
        fields = [
            "hospital", "token", "doctor_name", "department_name", "room", "session_date", "session_time",
            "approx_time", "uhid", "patient_name", "priority", "fee_npr", "payment", "status",
            "public_code", "issued_at", "note",
        ]

    def get_session_time(self, ticket) -> str:
        return f"{_local_hhmm(ticket.session_start_at)} to {_local_hhmm(ticket.session_end_at)}"

    def get_approx_time(self, ticket) -> str:
        return _local_hhmm(ticket.approx_time)

    def get_payment(self, ticket) -> str:
        if ticket.payment_reference:
            return f"Paid at counter (receipt {ticket.payment_reference})"
        return "Pay at the counter"

    def get_issued_at(self, ticket) -> str:
        from django.utils import timezone

        return timezone.localtime(ticket.created_at).strftime("%Y-%m-%d %H:%M")

    def get_note(self, ticket) -> str:
        if ticket.status == WalkInTicket.Status.ISSUED:
            return "Please check in at the desk on the day of your visit. The time is approximate."
        return "The time is approximate. Please wait for your token to be called."


class DoctorQueueTicketSerializer(serializers.ModelSerializer):
    """One line on the doctor's screen."""

    token = serializers.CharField()
    uhid = serializers.CharField(source="patient.uhid")
    patient_name = serializers.CharField(source="patient.name")
    priority = serializers.CharField(source="get_priority_reason_display")

    class Meta:
        model = WalkInTicket
        fields = [
            "id", "token", "status", "uhid", "patient_name", "priority_reason", "priority",
            "arrived_at", "called_at", "consultation_started_at", "recall_count", "room",
        ]


class DoctorQueueSerializer(serializers.Serializer):
    doctor_name = serializers.CharField()
    date = serializers.DateField()
    now_serving = DoctorQueueTicketSerializer(allow_null=True)
    waiting = DoctorQueueTicketSerializer(many=True, help_text="In calling order")
    not_arrived = serializers.IntegerField(help_text="Future-day style tickets still 'issued' today")
    completed = serializers.IntegerField()
    cancelled = serializers.IntegerField()
    no_show = serializers.IntegerField()


class DisplayBoardSerializer(serializers.ModelSerializer):
    """Managing boards (hospital or IT administrator)."""

    department_code = serializers.CharField(write_only=True)
    department_name = serializers.CharField(source="department.name", read_only=True)
    board_path = serializers.SerializerMethodField()

    class Meta:
        model = DisplayBoard
        fields = ["id", "name", "department_code", "department_name", "code", "is_active", "board_path"]
        read_only_fields = ["code"]

    def get_board_path(self, board) -> str:
        return f"/api/v1/queue/board/{board.code}/"

    def validate(self, attrs):
        if self.instance is not None:
            attrs.pop("department_code", None)        # a board stays in its department
        return attrs


class BoardServingSerializer(serializers.Serializer):
    label = serializers.CharField(help_text="W-003 for a walk-in, 'A 09:15' for an appointment")
    kind = serializers.ChoiceField(choices=["walk_in", "appointment"])


class BoardDoctorSerializer(serializers.Serializer):
    doctor_name = serializers.CharField()
    room = serializers.CharField()
    now_serving = BoardServingSerializer(allow_null=True)
    next_walk_in = serializers.ListField(child=serializers.CharField())
    walk_in_waiting = serializers.IntegerField()
    appointments_waiting = serializers.IntegerField()


class BoardDataSerializer(serializers.Serializer):
    board = serializers.CharField()
    facility = serializers.CharField()
    department = serializers.CharField()
    generated_at = serializers.DateTimeField()
    refresh_seconds = serializers.IntegerField()
    doctors = BoardDoctorSerializer(many=True)


class TicketStatusSerializer(serializers.Serializer):
    """Public ticket status (no login, opened from the QR). No patient name, UHID or ids."""

    token = serializers.CharField(source="ticket.token")
    status = serializers.CharField(source="ticket.status")
    status_text = serializers.CharField()
    doctor_name = serializers.CharField(source="ticket.practitioner.staff.full_name")
    department_name = serializers.CharField(source="ticket.department.name")
    room = serializers.CharField(source="ticket.room")
    session_date = serializers.DateField(source="ticket.session_date")
    session_time = serializers.SerializerMethodField()
    approx_time = serializers.SerializerMethodField()
    now_serving = serializers.CharField(allow_null=True, help_text="Token the doctor is seeing now")
    people_ahead = serializers.IntegerField(allow_null=True, help_text="Only while waiting")
    estimated_wait_minutes = serializers.IntegerField(allow_null=True, help_text="Only while waiting; an estimate")
    checked_at = serializers.DateTimeField()

    def get_session_time(self, data) -> str:
        ticket = data["ticket"]
        return f"{_local_hhmm(ticket.session_start_at)} to {_local_hhmm(ticket.session_end_at)}"

    def get_approx_time(self, data) -> str:
        return _local_hhmm(data["ticket"].approx_time)
