from rest_framework import serializers

from .analyzer_transport import MAX_BYTES, MIN_PROFILE_BYTES
from .models import LabInstrument, LabInstrumentProfile
from .serializers import CodeField, StrictSerializer


class InstrumentQuery(StrictSerializer):
    q = serializers.CharField(max_length=64, required=False)
    status = serializers.ChoiceField(choices=LabInstrument.Status.choices, required=False)


class InstrumentInput(StrictSerializer):
    code = CodeField()
    name = serializers.CharField(max_length=120)


class MappingInput(StrictSerializer):
    instrument_test_code = serializers.RegexField(r"^[A-Z][A-Z0-9_-]{0,31}$", trim_whitespace=False)
    instrument_unit = serializers.RegexField(r"^[ -~]{0,24}$", allow_blank=True, trim_whitespace=False)
    test_version_id = serializers.UUIDField()
    parameter_id = serializers.UUIDField()
    unit_id = serializers.UUIDField(allow_null=True)


class ProfileInput(StrictSerializer):
    expected_latest = serializers.IntegerField(min_value=0)
    interface = serializers.ChoiceField(choices=("synthetic_json",))
    message_version = serializers.IntegerField(min_value=1, max_value=1)
    max_payload_bytes = serializers.IntegerField(min_value=MIN_PROFILE_BYTES, max_value=MAX_BYTES)
    mappings = MappingInput(many=True, required=False, max_length=100)


class RotationInput(StrictSerializer):
    expected_latest_credential = serializers.UUIDField(allow_null=True)


class EmptyInput(StrictSerializer):
    pass


class MappingData(MappingInput):
    test_version_id = serializers.UUIDField(source="parameter.version_id")


class ProfileData(serializers.ModelSerializer):
    mappings = MappingData(many=True, read_only=True)
    approved = serializers.SerializerMethodField()

    def get_approved(self, row) -> bool:
        return hasattr(row, "approval")

    class Meta:
        model = LabInstrumentProfile
        fields = ("id", "number", "interface", "message_version", "max_payload_bytes", "approved", "created_at", "mappings")


class CredentialData(serializers.Serializer):
    id = serializers.UUIDField()
    created_at = serializers.DateTimeField()
    revoked_at = serializers.DateTimeField(allow_null=True)


class RotationData(CredentialData):
    authorization = serializers.CharField()


class InstrumentData(serializers.ModelSerializer):
    facility = serializers.CharField(source="facility.code")
    department = serializers.CharField(source="department.code")
    active_profile_id = serializers.UUIDField(allow_null=True)

    class Meta:
        model = LabInstrument
        fields = ("id", "code", "name", "facility", "department", "status", "active_profile_id")


class InstrumentDetail(InstrumentData):
    latest_credential = CredentialData(allow_null=True)

    class Meta(InstrumentData.Meta):
        fields = InstrumentData.Meta.fields + ("latest_credential",)


class WireObservation(StrictSerializer):
    test_code = serializers.RegexField(r"^[A-Z][A-Z0-9_-]{0,31}$")
    value = serializers.CharField(max_length=64)
    unit = serializers.CharField(max_length=24, allow_blank=True)


class SyntheticWireInput(StrictSerializer):
    schema_version = serializers.IntegerField(min_value=1, max_value=1)
    message_id = serializers.RegexField(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")
    specimen_reference = serializers.RegexField(r"^SIM-[A-Z0-9][A-Z0-9_-]{0,47}$")
    observations = WireObservation(many=True, min_length=1, max_length=48)


class ReceiptData(serializers.Serializer):
    receipt_id = serializers.UUIDField(source="pk")
    status = serializers.CharField()
    reason = serializers.CharField()
    received_at = serializers.DateTimeField()
    replayed = serializers.BooleanField()
