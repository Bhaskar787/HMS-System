from rest_framework import serializers

from apps.emergency.serializers import RecordedBySerializer
from apps.ipd.serializers import (  # noqa: F401 (some are used by the views only)
    AddendumInputSerializer, DepartmentOptionSerializer, DoctorOptionSerializer, ExpectedVersionSerializer, PlaceSerializer,
    ReasonSerializer, VisitPatientSerializer, text,
)

from .models import (
    BookingChange, ChecklistAnswer, ChecklistLine, ChecklistRecord, Implant, Operation, OperationConsent, OperationNoteAddendum,
    OperationNoteVersion, OperationReturn, Procedure, Stage, Theatre, TheatreChargeRule, TheatreEntry,
)
from .selectors import NOTE_FIELDS


def moment():
    return serializers.DateTimeField(required=False, allow_null=True)


# ---------------------------------------------------------------- setup

class TheatreChargeRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = TheatreChargeRule
        fields = ["block_minutes", "created_at"]
        read_only_fields = ["created_at"]
        extra_kwargs = {"block_minutes": {"min_value": 1, "max_value": 480}}


class TheatreSerializer(serializers.ModelSerializer):
    class Meta:
        model = Theatre
        fields = ["id", "code", "name", "is_active"]


class TheatreChangeSerializer(serializers.ModelSerializer):
    """The code stays: past charges carry it."""

    class Meta:
        model = Theatre
        fields = ["name", "is_active"]


class ProcedureSerializer(serializers.ModelSerializer):
    class Meta:
        model = Procedure
        fields = ["id", "code", "name", "is_active"]


class ProcedureChangeSerializer(serializers.ModelSerializer):
    class Meta:
        model = Procedure
        fields = ["name", "is_active"]


class ChecklistLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChecklistLine
        fields = ["id", "stage", "label", "is_required", "is_active", "position"]


class ChecklistLineChangeSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChecklistLine
        fields = ["label", "is_required", "is_active", "position"]


class TheatreSetupSerializer(serializers.Serializer):
    """`missing` lists what the hospital must still set up before the first booking."""

    charge_rule = TheatreChargeRuleSerializer(allow_null=True)
    theatres = TheatreSerializer(many=True)
    procedures = ProcedureSerializer(many=True)
    checklist = ChecklistLineSerializer(many=True)
    missing = serializers.ListField(child=serializers.CharField())
    departments = DepartmentOptionSerializer(many=True)
    doctors = DoctorOptionSerializer(many=True)


# ---------------------------------------------------------------- booking

class OperationListQuerySerializer(serializers.Serializer):
    date = serializers.DateField(required=False)
    search = serializers.CharField(max_length=40, required=False, allow_blank=True)


class BookOperationSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    department_id = serializers.IntegerField(min_value=1)
    procedure_id = serializers.UUIDField()
    side = serializers.ChoiceField(choices=Operation.Side.choices)
    details = text(500)
    urgency = serializers.ChoiceField(choices=Operation.Urgency.choices)
    anaesthesia = serializers.ChoiceField(choices=Operation.Anaesthesia.choices)
    theatre_id = serializers.UUIDField()
    surgeon_id = serializers.IntegerField(min_value=1)
    anaesthetist_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    starts_at = serializers.DateTimeField()
    ends_at = serializers.DateTimeField()


class ChangeBookingSerializer(serializers.Serializer):
    """Leave both times out to postpone without a new time. Anything else left out stays."""

    reason = text(300)
    theatre_id = serializers.UUIDField(required=False)
    surgeon_id = serializers.IntegerField(min_value=1, required=False)
    anaesthetist_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    anaesthesia = serializers.ChoiceField(choices=Operation.Anaesthesia.choices, required=False)
    starts_at = moment()
    ends_at = moment()


class TakeOverSerializer(ReasonSerializer):
    theatre_role = serializers.ChoiceField(choices=[("surgeon", "Surgeon"), ("anaesthetist", "Anaesthetist")])


class OperationRowSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    status = serializers.ChoiceField(choices=Operation.Status.choices)
    urgency = serializers.ChoiceField(choices=Operation.Urgency.choices)
    patient = VisitPatientSerializer()
    procedure = serializers.CharField()
    side = serializers.ChoiceField(choices=Operation.Side.choices)
    department_name = serializers.CharField()
    theatre_id = serializers.UUIDField()
    theatre = serializers.CharField()
    surgeon_id = serializers.IntegerField()
    surgeon_name = serializers.CharField()
    anaesthetist_id = serializers.IntegerField(allow_null=True)
    anaesthetist_name = serializers.CharField(allow_blank=True)
    anaesthesia = serializers.ChoiceField(choices=Operation.Anaesthesia.choices)
    starts_at = serializers.DateTimeField(allow_null=True)
    ends_at = serializers.DateTimeField(allow_null=True)
    bed = PlaceSerializer(allow_null=True, help_text="The ward bed, when the patient is admitted.")


class BookingChangeSerializer(RecordedBySerializer):
    theatre = serializers.CharField(source="theatre.name")
    surgeon_name = serializers.CharField(source="surgeon.staff.full_name")
    anaesthetist_name = serializers.CharField(source="anaesthetist.staff.full_name", default="")

    class Meta:
        model = BookingChange
        fields = ["id", "theatre", "surgeon_name", "anaesthetist_name", "anaesthesia", "starts_at", "ends_at", "reason",
                  "created_at", "recorded_by_name"]


# ---------------------------------------------------------------- consent and checklists

class ConsentSerializer(RecordedBySerializer):
    explained_by_name = serializers.CharField(source="explained_by.staff.full_name")

    class Meta:
        model = OperationConsent
        fields = ["id", "kind", "given_by", "relation", "witness", "explained_by_name", "covers_anaesthesia", "note", "created_at",
                  "recorded_by_name"]


class OperationConsentInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=OperationConsent.Kind.choices)
    given_by = text(200)
    relation = text(60)
    witness = text(200)
    doctor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    covers_anaesthesia = serializers.BooleanField(default=False)
    note = text(500)


class AnswerInputSerializer(serializers.Serializer):
    line_id = serializers.UUIDField()
    answer = serializers.ChoiceField(choices=ChecklistAnswer.Answer.choices)
    note = text(300)


class ConfirmStageSerializer(serializers.Serializer):
    stage = serializers.ChoiceField(choices=Stage.choices)
    at = moment()
    answers = AnswerInputSerializer(many=True)
    note = text(500)


class ChecklistAnswerSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChecklistAnswer
        fields = ["id", "label", "is_required", "answer", "note"]


class ChecklistRecordSerializer(RecordedBySerializer):
    answers = ChecklistAnswerSerializer(many=True)

    class Meta:
        model = ChecklistRecord
        fields = ["id", "stage", "booking_version", "at", "note", "created_at", "recorded_by_name", "answers"]


# ---------------------------------------------------------------- records in the theatre

class CorrectedMixin(serializers.Serializer):
    corrected = serializers.SerializerMethodField()

    def get_corrected(self, row) -> bool:
        return hasattr(row, "correction")


class TheatreEntrySerializer(CorrectedMixin, RecordedBySerializer):
    class Meta:
        model = TheatreEntry
        fields = ["id", "record", "kind", "at", "text", "dose", *TheatreEntry.MEASURES, "corrects_id", "corrected", "created_at",
                  "recorded_by_name"]


class TheatreEntryInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=TheatreEntry.Kind.choices)
    at = moment()
    dose = text(60)
    text = text(1000)
    corrects_id = serializers.UUIDField(required=False, allow_null=True)

    def get_fields(self):
        return {**super().get_fields(), **{
            name: serializers.IntegerField(min_value=low, max_value=high, required=False, allow_null=True)
            for name, (low, high) in TheatreEntry.MEASURES.items()}}


class ImplantSerializer(CorrectedMixin, RecordedBySerializer):
    from_stores = serializers.SerializerMethodField()

    class Meta:
        model = Implant
        fields = ["id", "name", "manufacturer", "batch_no", "serial_no", "expiry_date", "body_site", "quantity", "note",
                  "from_stores", "corrects_id", "corrected", "created_at", "recorded_by_name"]

    def get_from_stores(self, row) -> bool:
        return row.batch_id is not None


class ImplantInputSerializer(serializers.Serializer):
    batch_id = serializers.UUIDField(required=False, allow_null=True)
    name = text(200)
    manufacturer = text(200)
    batch_no = text(64)
    serial_no = text(80)
    expiry_date = serializers.DateField(required=False, allow_null=True)
    body_site = text(200)
    quantity = serializers.IntegerField(min_value=0, max_value=100, default=1)
    note = text(300)
    corrects_id = serializers.UUIDField(required=False, allow_null=True)


class SearchQuerySerializer(serializers.Serializer):
    q = serializers.CharField(min_length=2, max_length=80)


class ImplantBatchSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField(source="item.name")
    batch_no = serializers.CharField()
    serial_no = serializers.CharField(allow_blank=True)
    expiry_date = serializers.DateField(allow_null=True)


class RecallRowSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    operation_id = serializers.UUIDField()
    operation_number = serializers.CharField()
    operated_at = serializers.DateTimeField()
    surgeon_name = serializers.CharField()
    patient = VisitPatientSerializer()
    name = serializers.CharField()
    manufacturer = serializers.CharField(allow_blank=True)
    batch_no = serializers.CharField(allow_blank=True)
    serial_no = serializers.CharField(allow_blank=True)
    expiry_date = serializers.DateField(allow_null=True)
    body_site = serializers.CharField()
    quantity = serializers.IntegerField()


class RecallSerializer(serializers.Serializer):
    """`hidden_count` are matching implants in patients the caller may not see."""

    implants = RecallRowSerializer(many=True)
    hidden_count = serializers.IntegerField()


class LeaveSerializer(serializers.Serializer):
    at = moment()


class OperationReturnInputSerializer(serializers.Serializer):
    destination = serializers.ChoiceField(choices=OperationReturn.Destination.choices)
    at = moment()
    condition = text(5000)
    handed_to = text(200)


class ReturnSerializer(RecordedBySerializer):
    class Meta:
        model = OperationReturn
        fields = ["destination", "at", "condition", "handed_to", "recorded_by_name"]


class OperationDetailSerializer(OperationRowSerializer):
    details = serializers.CharField(allow_blank=True)
    booking_version = serializers.IntegerField()
    admission_id = serializers.UUIDField(allow_null=True)
    entered_at = serializers.DateTimeField(allow_null=True)
    left_at = serializers.DateTimeField(allow_null=True)
    closed_at = serializers.DateTimeField(allow_null=True)
    cancel_reason = serializers.CharField(allow_blank=True)
    is_surgeon = serializers.BooleanField(help_text="The signed-in user is the surgeon.")
    pre_op_done = serializers.BooleanField()
    consent_problem = serializers.CharField(allow_blank=True)
    note_status = serializers.ChoiceField(choices=[("none", "Not started"), ("draft", "Draft"), ("signed", "Signed")])
    booking_history = BookingChangeSerializer(many=True)
    consents = ConsentSerializer(many=True)
    checklists = ChecklistRecordSerializer(many=True)
    entries = TheatreEntrySerializer(many=True)
    implants = ImplantSerializer(many=True)
    return_record = ReturnSerializer(allow_null=True)


# ---------------------------------------------------------------- operation note

class NoteSectionsSerializer(serializers.ModelSerializer):
    class Meta:
        model = OperationNoteVersion
        fields = list(NOTE_FIELDS)
        extra_kwargs = {name: {"max_length": 20000} for name in NOTE_FIELDS}


class OperationNoteInputSerializer(NoteSectionsSerializer):
    """`version` is the version you loaded, 0 when starting."""

    version = serializers.IntegerField(min_value=0)

    class Meta(NoteSectionsSerializer.Meta):
        fields = ["version", *NOTE_FIELDS]


class OperationNoteAddendumSerializer(RecordedBySerializer):
    class Meta:
        model = OperationNoteAddendum
        fields = ["id", "text", "created_at", "recorded_by_name"]


class OperationNoteSerializer(serializers.Serializer):
    """A draft is shown only to the surgeon."""

    version = serializers.IntegerField()
    signed_at = serializers.DateTimeField(allow_null=True)
    signed_by_name = serializers.CharField(allow_blank=True)
    can_write = serializers.BooleanField()
    sections = NoteSectionsSerializer(allow_null=True)
    addenda = OperationNoteAddendumSerializer(many=True)
