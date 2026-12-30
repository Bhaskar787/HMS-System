from rest_framework import serializers

from apps.emr.serializers import VitalsInputSerializer, VitalsSerializer
from apps.ipd.serializers import (
    AdmissionRowSerializer, FluidSerializer, FluidTotalsSerializer, RecordedBySerializer, text,
)
from apps.ot.serializers import CorrectedMixin

from .models import FlowsheetEntry, GCS_LIMITS, IcuUnit, SOFA_PARTS, SofaScore, VENTILATOR_LIMITS


def number(low, high):
    return serializers.IntegerField(min_value=low, max_value=high, required=False, allow_null=True)


class IcuUnitSerializer(serializers.ModelSerializer):
    ward_id = serializers.UUIDField()
    ward_name = serializers.CharField(source="ward.name", read_only=True)

    class Meta:
        model = IcuUnit
        fields = ["id", "ward_id", "ward_name", "kind", "started_at"]
        read_only_fields = ["started_at"]


class IcuUnitKindSerializer(serializers.ModelSerializer):
    class Meta:
        model = IcuUnit
        fields = ["kind"]


class IcuWardOptionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    name = serializers.CharField()


class IcuSetupSerializer(serializers.Serializer):
    units = IcuUnitSerializer(many=True)
    wards = IcuWardOptionSerializer(many=True)


class FlowsheetEntrySerializer(CorrectedMixin, RecordedBySerializer):
    """`gcs_total` is empty when speech could not be tested."""

    gcs_total = serializers.IntegerField(allow_null=True)

    class Meta:
        model = FlowsheetEntry
        fields = ["id", "at", "vitals_id", "ventilator_mode", *VENTILATOR_LIMITS, *GCS_LIMITS, "verbal_not_testable", "gcs_total",
                  "note", "corrects_id", "corrected", "created_at", "recorded_by_name"]


class SofaSerializer(CorrectedMixin, RecordedBySerializer):
    """`total` is empty until all six parts are scored."""

    total = serializers.IntegerField(allow_null=True)

    class Meta:
        model = SofaScore
        fields = ["id", "at", *SOFA_PARTS, "total", "note", "corrects_id", "corrected", "created_at", "recorded_by_name"]


class IcuPatientSerializer(AdmissionRowSerializer):
    unit_kind = serializers.ChoiceField(choices=IcuUnit.Kind.choices)
    in_unit_since = serializers.DateTimeField()
    last_vitals_at = serializers.DateTimeField(allow_null=True)
    missing_hours = serializers.IntegerField(help_text="Full hours without vitals in the last 24.")
    ventilation = FlowsheetEntrySerializer(allow_null=True, help_text="The newest entry with ventilator settings.")
    gcs = FlowsheetEntrySerializer(allow_null=True, help_text="The newest entry with a GCS.")
    sofa = SofaSerializer(allow_null=True)


class FlowsheetHourSerializer(serializers.Serializer):
    hour = serializers.DateTimeField()
    in_unit = serializers.BooleanField()
    is_missing = serializers.BooleanField(help_text="A full hour in the unit without vitals.")
    vitals = VitalsSerializer(many=True)
    entries = FlowsheetEntrySerializer(many=True)
    intake = serializers.IntegerField()
    output = serializers.IntegerField()


class IcuPeriodSerializer(serializers.Serializer):
    ward = serializers.CharField()
    kind = serializers.ChoiceField(choices=IcuUnit.Kind.choices)
    started_at = serializers.DateTimeField()
    ended_at = serializers.DateTimeField(allow_null=True)


class FlowsheetSerializer(serializers.Serializer):
    admission = AdmissionRowSerializer()
    date = serializers.DateField()
    now = serializers.DateTimeField()
    periods = IcuPeriodSerializer(many=True)
    missing_in_stay = serializers.IntegerField()
    hours = FlowsheetHourSerializer(many=True)
    fluids = FluidSerializer(many=True)
    day_total = FluidTotalsSerializer()
    sofa = SofaSerializer(many=True)


class FlowsheetQuerySerializer(serializers.Serializer):
    date = serializers.DateField(required=False)


class IcuVitalsInputSerializer(VitalsInputSerializer):
    """The same measurements and limits as everywhere else. Time and correction come from the entry."""

    taken_at = note = corrects = None


class EntryRecordSerializer(serializers.Serializer):
    at = serializers.DateTimeField(required=False, allow_null=True)
    vitals = IcuVitalsInputSerializer(required=False, allow_null=True)
    ventilator_mode = text(60)
    verbal_not_testable = serializers.BooleanField(default=False)
    note = text(500)
    corrects_id = serializers.UUIDField(required=False, allow_null=True)

    def get_fields(self):
        return {**super().get_fields(), **{
            name: number(low, high) for name, (low, high) in {**VENTILATOR_LIMITS, **GCS_LIMITS}.items()}}


class SofaInputSerializer(serializers.Serializer):
    at = serializers.DateTimeField(required=False, allow_null=True)
    note = text(500)
    corrects_id = serializers.UUIDField(required=False, allow_null=True)

    def get_fields(self):
        return {**super().get_fields(), **{name: number(0, 4) for name in SOFA_PARTS}}
