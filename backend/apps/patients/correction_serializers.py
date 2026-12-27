from django.utils import timezone
from rest_framework import serializers

from .models import Patient, PatientCategory, PatientIdentifier
from .normalize import normalize_name
from .serializers import PatientAddressInputSerializer


class StrictSerializer(serializers.Serializer):
    def to_internal_value(self, data):
        if not isinstance(data, dict):
            raise serializers.ValidationError("Expected an object.")
        unknown = set(data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({key: "Unsupported field." for key in sorted(unknown)})
        return super().to_internal_value(data)


class ContactCorrection(StrictSerializer):
    id = serializers.IntegerField(min_value=1)
    value = serializers.CharField(max_length=120, trim_whitespace=True)


class IdentifierCorrection(StrictSerializer):
    id = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(choices=PatientIdentifier.Kind.choices)
    issuer = serializers.CharField(max_length=50, allow_blank=True, default="")
    value = serializers.CharField(max_length=200, trim_whitespace=True, write_only=True)


class CorrectionChanges(StrictSerializer):
    name = serializers.CharField(max_length=200, required=False)
    name_local = serializers.CharField(max_length=200, required=False, allow_blank=True)
    sex = serializers.ChoiceField(choices=Patient.Sex.choices, required=False)
    dob = serializers.DateField(required=False, allow_null=True)
    dob_is_estimated = serializers.BooleanField(required=False)
    category = serializers.PrimaryKeyRelatedField(queryset=PatientCategory.objects.filter(is_active=True),
                                                   required=False, allow_null=True)
    address = PatientAddressInputSerializer(required=False)
    contact = ContactCorrection(required=False)
    identifier = IdentifierCorrection(required=False)

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one correction.")
        if "name" in attrs and not normalize_name(attrs["name"]):
            raise serializers.ValidationError({"name": "Enter a valid name."})
        if attrs.get("dob") and attrs["dob"] > timezone.localdate():
            raise serializers.ValidationError({"dob": "Date of birth cannot be in the future."})
        if set(attrs).intersection({"address", "contact", "identifier"}) and len(attrs) != 1:
            raise serializers.ValidationError("Submit address, contact and identifier corrections separately.")
        return attrs


class CorrectionInput(StrictSerializer):
    changes = CorrectionChanges()
    reason = serializers.CharField(min_length=8, max_length=500)
    confirmation = serializers.CharField(max_length=128, required=False, allow_null=True, write_only=True)
    password = serializers.CharField(max_length=256, required=False, allow_null=True, write_only=True, trim_whitespace=False)


class CorrectionPreview(StrictSerializer):
    patient_uhid = serializers.CharField()
    values = serializers.JSONField()
    dependencies = serializers.ListField(child=serializers.CharField())
    blockers = serializers.ListField(child=serializers.CharField())
    confirmation = serializers.CharField(allow_null=True)


class CorrectionHistoryEntry(serializers.Serializer):
    version = serializers.IntegerField()
    fields = serializers.ListField(child=serializers.CharField())
    changes = serializers.JSONField()
    reason = serializers.CharField()
    actor = serializers.CharField()
    created_at = serializers.DateTimeField()
    outcome = serializers.CharField()
