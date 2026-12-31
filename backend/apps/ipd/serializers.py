from django.utils import timezone
from rest_framework import serializers

from apps.charges.models import PendingCharge
from apps.emergency.models import AdmissionRequest
from apps.emergency.serializers import (  # noqa: F401 (some are used by the views only)
    AddendumInputSerializer, DepartmentOptionSerializer, ExpectedVersionSerializer, ReasonSerializer, RecordedBySerializer,
    VisitPatientSerializer,
)
from apps.emr.models import Encounter, PrescriptionItem
from apps.emr.serializers import person_name
from apps.identity.models import PractitionerProfile

from .models import (
    Admission, AdmissionParticulars, Bed, BedChargeRule, BedClass, BedEvent, BedStay, ChecklistItem, Discharge, DoctorHandover,
    DoseRecord, FluidEntry, GatePass, MedicationOrder, Room, SettlementClearance, ShiftAcknowledgement, SummaryAddendum,
    SummaryVersion, Ward, WardNote,
)
from .selectors import SUMMARY_FIELDS


def text(length, **options):
    return serializers.CharField(max_length=length, **{"allow_blank": True, "default": "", **options})


# ---------------------------------------------------------------- setup and beds

class ChargeRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = BedChargeRule
        fields = ["unit", "cutoff_hour", "move_rule", "created_at"]
        read_only_fields = ["created_at"]
        extra_kwargs = {"cutoff_hour": {"min_value": 0, "max_value": 23, "default": None}}


class BedClassSerializer(serializers.ModelSerializer):
    class Meta:
        model = BedClass
        fields = ["id", "code", "name", "is_active"]


class BedClassChangeSerializer(serializers.ModelSerializer):
    """The code stays: past charges carry it."""

    class Meta:
        model = BedClass
        fields = ["name", "is_active"]


class RoomSerializer(serializers.ModelSerializer):
    ward_id = serializers.UUIDField()

    class Meta:
        model = Room
        fields = ["id", "ward_id", "code", "name"]


class WardSerializer(serializers.ModelSerializer):
    rooms = RoomSerializer(many=True, read_only=True)

    class Meta:
        model = Ward
        fields = ["id", "code", "name", "rooms"]


class WardBedSerializer(serializers.ModelSerializer):
    room_id = serializers.UUIDField()
    bed_class_id = serializers.UUIDField()

    class Meta:
        model = Bed
        fields = ["id", "room_id", "bed_class_id", "code", "is_active"]


class ChecklistItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ChecklistItem
        fields = ["id", "label", "is_required", "is_active", "position"]


class SetupSerializer(serializers.Serializer):
    """`charge_rule` is null until the hospital has chosen how bed time is charged."""

    charge_rule = ChargeRuleSerializer(allow_null=True)
    bed_classes = BedClassSerializer(many=True)
    wards = WardSerializer(many=True)
    checklist = ChecklistItemSerializer(many=True)


class PlaceSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    code = serializers.CharField()
    room = serializers.CharField()
    ward_id = serializers.UUIDField()
    ward = serializers.CharField()


class BoardBedSerializer(PlaceSerializer):
    room_id = serializers.UUIDField()
    bed_class_id = serializers.UUIDField()
    bed_class = serializers.CharField()
    status = serializers.ChoiceField(choices=Bed.Status.choices)
    status_since = serializers.DateTimeField()
    blocked_reason = serializers.CharField(allow_blank=True)
    is_active = serializers.BooleanField()
    admission_id = serializers.UUIDField(allow_null=True)
    admission_number = serializers.CharField(allow_blank=True)
    patient_id = serializers.UUIDField(allow_null=True)
    patient_name = serializers.CharField(allow_blank=True)
    reservation_note = serializers.CharField(allow_blank=True)


class BedActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=[("block", "Block"), ("unblock", "Unblock"), ("cleaned", "Cleaned")])
    reason = text(300)


class ReserveSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    note = text(300)


class BedStatusSerializer(serializers.ModelSerializer):
    class Meta:
        model = Bed
        fields = ["id", "code", "status", "status_since", "blocked_reason"]


class BedEventSerializer(RecordedBySerializer):
    class Meta:
        model = BedEvent
        fields = ["id", "from_status", "to_status", "reason", "at", "recorded_by_name"]


# ---------------------------------------------------------------- admission

class DoctorOptionSerializer(serializers.ModelSerializer):
    name = serializers.CharField(source="staff.full_name")

    class Meta:
        model = PractitionerProfile
        fields = ["id", "name", "specialty"]


class WaitingRequestSerializer(serializers.ModelSerializer):
    """An emergency request for a bed. The reason becomes the admission's first diagnosis text."""

    patient_id = serializers.UUIDField(source="visit.patient_id")
    patient_name = serializers.CharField(source="visit.patient.name")
    patient_uhid = serializers.CharField(source="visit.patient.uhid")
    visit_number = serializers.CharField(source="visit.encounter.number")
    department_name = serializers.CharField(source="department.name")
    requested_by_name = serializers.CharField(source="requested_by.staff.full_name")

    class Meta:
        model = AdmissionRequest
        fields = ["id", "patient_id", "patient_name", "patient_uhid", "visit_number", "department_id", "department_name",
                  "requested_by_id", "requested_by_name", "requested_at", "reason"]


class OpdVisitSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name")
    doctor_name = serializers.CharField(source="practitioner.staff.full_name")

    class Meta:
        model = Encounter
        fields = ["id", "number", "opened_at", "department_id", "department_name", "practitioner_id", "doctor_name"]


class AdmitOptionsSerializer(serializers.Serializer):
    ready = serializers.BooleanField(help_text="False until bed charging is set up.")
    departments = DepartmentOptionSerializer(many=True)
    doctors = DoctorOptionSerializer(many=True)
    admission_request = WaitingRequestSerializer(allow_null=True)
    opd_visits = OpdVisitSerializer(many=True)


class ParticularsSerializer(RecordedBySerializer):
    class Meta:
        model = AdmissionParticulars
        fields = ["id", "attendant_name", "attendant_relation", "attendant_phone", "consent_treatment",
                  "consent_share_information", "consent_estimate", "consent_by", "estimate_amount", "estimate_note",
                  "created_at", "recorded_by_name"]
        read_only_fields = ["id", "created_at", "recorded_by_name"]


class AdmitSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    bed_id = serializers.UUIDField()
    department_id = serializers.IntegerField(min_value=1)
    doctor_id = serializers.IntegerField(min_value=1)
    diagnosis = serializers.CharField(max_length=2000)
    admission_request_id = serializers.UUIDField(required=False, allow_null=True)
    opd_encounter_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    particulars = ParticularsSerializer(required=False)


class AdmittedSerializer(serializers.ModelSerializer):
    number = serializers.CharField(source="encounter.number")
    patient_name = serializers.CharField(source="patient.name")

    class Meta:
        model = Admission
        fields = ["id", "number", "patient_name", "status", "admitted_at"]


class AdmissionRowSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    encounter_id = serializers.IntegerField()
    number = serializers.CharField()
    status = serializers.ChoiceField(choices=Admission.Status.choices)
    patient = VisitPatientSerializer()
    source = serializers.ChoiceField(choices=Admission.Source.choices)
    admitted_at = serializers.DateTimeField()
    closed_at = serializers.DateTimeField(allow_null=True)
    department_name = serializers.CharField()
    doctor_id = serializers.IntegerField()
    doctor_name = serializers.CharField()
    bed = PlaceSerializer()
    bed_since = serializers.DateTimeField()
    bed_class = serializers.CharField()


class AdmissionListQuerySerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=Admission.Status.choices, required=False)
    search = serializers.CharField(max_length=40, required=False, allow_blank=True)


class BedStaySerializer(serializers.ModelSerializer):
    ward = serializers.CharField(source="bed.room.ward.name")
    room = serializers.CharField(source="bed.room.code")
    bed = serializers.CharField(source="bed.code")
    bed_class = serializers.CharField(source="bed_class.name")

    class Meta:
        model = BedStay
        fields = ["id", "ward", "room", "bed", "bed_class", "started_at", "ended_at", "reason"]


class DoctorHandoverSerializer(serializers.ModelSerializer):
    doctor_name = serializers.CharField(source="practitioner.staff.full_name")

    class Meta:
        model = DoctorHandover
        fields = ["id", "doctor_name", "reason", "at"]


class DischargeSerializer(RecordedBySerializer):
    class Meta:
        model = Discharge
        fields = ["kind", "at", "note", "referred_to", "risks_explained", "signed_by_name", "signed_by_relation", "died_at",
                  "last_seen_at", "recorded_by_name"]


class DischargeInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=Discharge.Kind.choices)
    note = serializers.CharField(max_length=5000, allow_blank=True, required=False)
    referred_to = serializers.CharField(max_length=200, allow_blank=True, required=False)
    risks_explained = serializers.BooleanField(required=False)
    signed_by_name = serializers.CharField(max_length=200, allow_blank=True, required=False)
    signed_by_relation = serializers.CharField(max_length=60, allow_blank=True, required=False)
    died_at = serializers.DateTimeField(required=False, allow_null=True)
    last_seen_at = serializers.DateTimeField(required=False, allow_null=True)


class ClearanceSerializer(RecordedBySerializer):
    class Meta:
        model = SettlementClearance
        fields = ["reason", "created_at", "recorded_by_name"]


class GatePassSerializer(RecordedBySerializer):
    class Meta:
        model = GatePass
        fields = ["number", "released_to", "created_at", "recorded_by_name"]


class GatePassInputSerializer(serializers.Serializer):
    released_to = text(200)


class BedTimeSerializer(serializers.Serializer):
    bed_class = serializers.CharField()
    quantity = serializers.IntegerField()


class AdmissionDetailSerializer(AdmissionRowSerializer):
    diagnosis = serializers.CharField()
    cancel_reason = serializers.CharField(allow_blank=True)
    is_my_patient = serializers.BooleanField()
    bed_time_unit = serializers.ChoiceField(choices=BedChargeRule.Unit.choices)
    bed_time = BedTimeSerializer(many=True)
    bed_history = BedStaySerializer(many=True)
    doctor_history = DoctorHandoverSerializer(many=True)
    discharge = DischargeSerializer(allow_null=True)
    clearance = ClearanceSerializer(allow_null=True)
    gate_pass = GatePassSerializer(allow_null=True)
    summary_status = serializers.ChoiceField(choices=[("none", "Not started"), ("draft", "Draft"), ("signed", "Signed")])


class TransferSerializer(ReasonSerializer):
    bed_id = serializers.UUIDField()


# ---------------------------------------------------------------- notes

class NoteSerializer(RecordedBySerializer):
    corrected = serializers.SerializerMethodField()

    class Meta:
        model = WardNote
        fields = ["id", "noted_at", "text", "plan", "corrects_id", "corrected", "created_at", "recorded_by_name"]

    def get_corrected(self, note) -> bool:
        return hasattr(note, "correction")


class NursingNoteInputSerializer(serializers.Serializer):
    text = serializers.CharField(max_length=5000)
    noted_at = serializers.DateTimeField(required=False, allow_null=True)
    corrects_id = serializers.UUIDField(required=False, allow_null=True)


class RoundNoteInputSerializer(NursingNoteInputSerializer):
    plan = text(5000)


# ---------------------------------------------------------------- leaving

class ChecklistRowSerializer(serializers.Serializer):
    item_id = serializers.UUIDField(source="item.pk")
    label = serializers.CharField(source="item.label")
    is_required = serializers.BooleanField(source="item.is_required")
    done = serializers.BooleanField()
    note = serializers.SerializerMethodField()
    recorded_by_name = serializers.SerializerMethodField()
    recorded_at = serializers.SerializerMethodField()

    def get_note(self, row) -> str:
        return row["tick"].note if row["tick"] else ""

    def get_recorded_by_name(self, row) -> str:
        return person_name(row["tick"].created_by) if row["tick"] else ""

    def get_recorded_at(self, row) -> str | None:
        return timezone.localtime(row["tick"].created_at).isoformat() if row["tick"] else None


class TickSerializer(serializers.Serializer):
    item_id = serializers.UUIDField()
    done = serializers.BooleanField()
    note = text(300)


class SummarySectionsSerializer(serializers.ModelSerializer):
    class Meta:
        model = SummaryVersion
        fields = list(SUMMARY_FIELDS)
        extra_kwargs = {name: {"max_length": 20000} for name in SUMMARY_FIELDS}


class SummaryInputSerializer(SummarySectionsSerializer):
    """`version` is the version you loaded, 0 when starting."""

    version = serializers.IntegerField(min_value=0)

    class Meta(SummarySectionsSerializer.Meta):
        fields = ["version", *SUMMARY_FIELDS]


class SummaryAddendumSerializer(RecordedBySerializer):
    class Meta:
        model = SummaryAddendum
        fields = ["id", "text", "created_at", "recorded_by_name"]


class SummarySerializer(serializers.Serializer):
    """A draft, and the text assembled from the record, are shown only to the treating doctor."""

    version = serializers.IntegerField()
    signed_at = serializers.DateTimeField(allow_null=True)
    signed_by_name = serializers.CharField(allow_blank=True)
    can_write = serializers.BooleanField()
    sections = SummarySectionsSerializer(allow_null=True)
    assembled = SummarySectionsSerializer(allow_null=True)
    addenda = SummaryAddendumSerializer(many=True)


class ChargeSerializer(serializers.ModelSerializer):
    class Meta:
        model = PendingCharge
        fields = ["id", "description", "quantity", "unit_price", "occurred_at"]


class SettlementSerializer(serializers.Serializer):
    basis = serializers.CharField(allow_blank=True, help_text="paid, credit, exception, or empty: may not leave yet")
    is_clear = serializers.BooleanField()
    unbilled = serializers.IntegerField()
    due = serializers.DecimalField(max_digits=14, decimal_places=2)
    credit = serializers.DecimalField(max_digits=14, decimal_places=2)


class LeavingRowSerializer(AdmissionRowSerializer):
    outcome = serializers.ChoiceField(choices=Discharge.Kind.choices)
    clearance = ClearanceSerializer(allow_null=True)
    settlement = SettlementSerializer()
    charges = ChargeSerializer(many=True)


# ---------------------------------------------------------------- nursing

class WorklistRowSerializer(AdmissionRowSerializer):
    doses_due = serializers.IntegerField()
    last_vitals_at = serializers.DateTimeField(allow_null=True)


class WorklistQuerySerializer(serializers.Serializer):
    ward = serializers.UUIDField(required=False)


class WardOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Ward
        fields = ["id", "code", "name"]


class WorklistSerializer(serializers.Serializer):
    wards = WardOptionSerializer(many=True)
    patients = WorklistRowSerializer(many=True)


class FluidSerializer(RecordedBySerializer):
    corrected = serializers.SerializerMethodField()

    class Meta:
        model = FluidEntry
        fields = ["id", "direction", "kind", "volume_ml", "at", "note", "corrects_id", "corrected", "recorded_by_name"]

    def get_corrected(self, entry) -> bool:
        return hasattr(entry, "correction")


class FluidInputSerializer(serializers.Serializer):
    direction = serializers.ChoiceField(choices=FluidEntry.Direction.choices)
    kind = serializers.ChoiceField(choices=FluidEntry.Kind.choices)
    volume_ml = serializers.IntegerField(min_value=1, max_value=20000, required=False, allow_null=True)
    at = serializers.DateTimeField(required=False, allow_null=True)
    note = text(300)
    corrects_id = serializers.UUIDField(required=False, allow_null=True)


class FluidTotalsSerializer(serializers.Serializer):
    intake = serializers.IntegerField()
    output = serializers.IntegerField()
    balance = serializers.IntegerField()


class FluidChartSerializer(serializers.Serializer):
    entries = FluidSerializer(many=True)
    last_24_hours = FluidTotalsSerializer()
    whole_stay = FluidTotalsSerializer()


class HandoverItemInputSerializer(serializers.Serializer):
    admission_id = serializers.UUIDField()
    note = serializers.CharField(max_length=2000)


class HandoverInputSerializer(serializers.Serializer):
    ward_id = serializers.UUIDField()
    shift = serializers.CharField(max_length=60)
    summary = serializers.CharField(max_length=5000)
    items = HandoverItemInputSerializer(many=True, required=False)


class AcknowledgeSerializer(serializers.Serializer):
    note = text(500)


class HandoverItemSerializer(serializers.Serializer):
    admission_id = serializers.UUIDField()
    patient_name = serializers.CharField(source="admission.patient.name")
    note = serializers.CharField()


class AcknowledgementSerializer(RecordedBySerializer):
    class Meta:
        model = ShiftAcknowledgement
        fields = ["note", "created_at", "recorded_by_name"]


class HandoverSerializer(serializers.Serializer):
    """`hidden_count` is how many patient lines the reader may not see."""

    id = serializers.UUIDField()
    ward_name = serializers.CharField()
    shift = serializers.CharField()
    summary = serializers.CharField()
    created_at = serializers.DateTimeField()
    written_by_name = serializers.CharField()
    is_mine = serializers.BooleanField()
    items = HandoverItemSerializer(many=True)
    hidden_count = serializers.IntegerField()
    acknowledgement = AcknowledgementSerializer(allow_null=True)


class DrugItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()
    generic_name = serializers.CharField(allow_blank=True)
    is_high_alert = serializers.BooleanField()
    is_narcotic = serializers.BooleanField()


class OrderSerializer(serializers.ModelSerializer):
    prescriber_name = serializers.CharField(source="prescriber.staff.full_name")
    stopped_by_name = serializers.SerializerMethodField()

    class Meta:
        model = MedicationOrder
        fields = ["id", "drug_name", "strength", "dose", "route", "schedule", "dose_times", "instructions", "is_high_alert",
                  "is_controlled", "starts_at", "ends_at", "status", "prescriber_name", "prescriber_council",
                  "prescriber_registration_no", "stopped_at", "stopped_by_name", "stop_reason"]

    def get_stopped_by_name(self, order) -> str:
        return person_name(order.stopped_by)


class OrderInputSerializer(serializers.Serializer):
    item_id = serializers.UUIDField(required=False, allow_null=True)
    drug_name = serializers.CharField(max_length=200)
    strength = text(50)
    dose = serializers.CharField(max_length=50)
    route = serializers.ChoiceField(choices=PrescriptionItem.Route.choices)
    schedule = serializers.ChoiceField(choices=MedicationOrder.Schedule.choices)
    dose_times = serializers.ListField(child=serializers.TimeField(format="%H:%M", input_formats=["%H:%M"]),
                                       max_length=24, default=list)
    instructions = text(300)
    is_high_alert = serializers.BooleanField(default=False)
    is_controlled = serializers.BooleanField(default=False)
    starts_at = serializers.DateTimeField(required=False, allow_null=True)
    ends_at = serializers.DateTimeField(required=False, allow_null=True)


class DoseSerializer(RecordedBySerializer):
    verified_by_name = serializers.SerializerMethodField()
    corrected = serializers.SerializerMethodField()

    class Meta:
        model = DoseRecord
        fields = ["id", "scheduled_for", "outcome", "acted_at", "dose_given", "reason", "recorded_by_name", "verified_by_name",
                  "corrects_id", "corrected", "created_at"]

    def get_verified_by_name(self, dose) -> str:
        return person_name(dose.verified_by)

    def get_corrected(self, dose) -> bool:
        return hasattr(dose, "correction")


class SecondNurseSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=128, write_only=True, trim_whitespace=False)


class DoseInputSerializer(serializers.Serializer):
    """`seen_records` is the order's record_count on the chart you are looking at: if another
    dose was recorded since, nothing is saved."""

    outcome = serializers.ChoiceField(choices=DoseRecord.Outcome.choices)
    seen_records = serializers.IntegerField(min_value=0)
    scheduled_for = serializers.DateTimeField(required=False, allow_null=True)
    acted_at = serializers.DateTimeField(required=False, allow_null=True)
    dose_given = text(50)
    reason = text(300)
    corrects_id = serializers.UUIDField(required=False, allow_null=True)
    second_nurse = SecondNurseSerializer(required=False, allow_null=True)


class DoseSlotSerializer(serializers.Serializer):
    scheduled_for = serializers.DateTimeField()
    outcome = serializers.CharField(allow_blank=True)
    is_due = serializers.BooleanField()


class ChartRowSerializer(serializers.Serializer):
    order = OrderSerializer()
    needs_second_nurse = serializers.BooleanField()
    records = DoseSerializer(many=True)
    record_count = serializers.IntegerField()
    slots = DoseSlotSerializer(many=True)
    overdue = serializers.ListField(child=serializers.DateTimeField())


class ChartSerializer(serializers.Serializer):
    date = serializers.DateField()
    now = serializers.DateTimeField()
    orders = ChartRowSerializer(many=True)


class ChartQuerySerializer(serializers.Serializer):
    date = serializers.DateField(required=False)


class DrugQuerySerializer(serializers.Serializer):
    q = serializers.CharField(min_length=2, max_length=60)
