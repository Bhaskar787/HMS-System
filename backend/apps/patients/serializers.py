from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import EmailValidator
from rest_framework import serializers

from apps.core.models import District, LocalLevel, Province

from .models import (
    Consent,
    Patient,
    PatientAddress,
    PatientCategory,
    PatientContact,
    PatientIdentifier,
    PatientRelationship,
)
from .normalize import normalize_contact, normalize_name


class PatientContactInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=PatientContact.Kind.choices)
    value = serializers.CharField(max_length=120)
    belongs_to = serializers.ChoiceField(choices=PatientContact.BelongsTo.choices, default="self")
    is_primary = serializers.BooleanField(default=False)

    def validate(self, attrs):
        value = attrs["value"]
        kind = attrs["kind"]
        if kind == PatientContact.Kind.EMAIL:
            try:
                EmailValidator()(value)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({"value": str(exc)}) from exc
        elif not 7 <= len(normalize_contact(kind or "mobile", value)) <= 15:
            raise serializers.ValidationError({"value": "Enter a valid phone number (7 to 15 digits)."})
        attrs["value"] = value.strip()
        return attrs


class PatientAddressInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=PatientAddress.Kind.choices, default="permanent")
    province = serializers.PrimaryKeyRelatedField(queryset=Province.objects.all(), required=False, allow_null=True)
    district = serializers.PrimaryKeyRelatedField(queryset=District.objects.all(), required=False, allow_null=True)
    local_level = serializers.PrimaryKeyRelatedField(queryset=LocalLevel.objects.all(), required=False, allow_null=True)
    ward_no = serializers.IntegerField(required=False, allow_null=True, min_value=1, max_value=99)
    street = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    is_current = serializers.BooleanField(default=True)

    def validate(self, attrs):
        district = attrs.get("district")
        province = attrs.get("province")
        local_level = attrs.get("local_level")
        if district and province and district.province_id != province.id:
            raise serializers.ValidationError({"district": "District does not belong to the selected province."})
        if local_level:
            if district and local_level.district_id != district.id:
                raise serializers.ValidationError({"local_level": "Local level does not belong to the selected district."})
            if province and local_level.district.province_id != province.id:
                raise serializers.ValidationError({"local_level": "Local level does not belong to the selected province."})
            if not attrs.get("district"):
                attrs["district"] = local_level.district
            if not attrs.get("province"):
                attrs["province"] = local_level.district.province
        elif district:
            if not attrs.get("province"):
                attrs["province"] = district.province
        return attrs


class PatientRelationshipInputSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    relation = serializers.CharField(max_length=50)
    is_guardian = serializers.BooleanField(default=False)
    is_emergency_contact = serializers.BooleanField(default=False)
    related_uhid = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")


class PatientIdentifierInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=PatientIdentifier.Kind.choices)
    value = serializers.CharField(max_length=200, trim_whitespace=True)
    issuer = serializers.CharField(max_length=50, required=False, allow_blank=True, default="")

    def validate_value(self, value):
        if not value.strip():
            raise serializers.ValidationError("Identifier value cannot be blank.")
        return value.strip()


class ConsentInputSerializer(serializers.Serializer):
    kind = serializers.ChoiceField(choices=Consent.Kind.choices)
    text_version = serializers.CharField(max_length=20)


class PatientRegistrationSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    name_local = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    sex = serializers.ChoiceField(choices=Patient.Sex.choices)
    dob = serializers.DateField()
    dob_is_estimated = serializers.BooleanField(default=False)
    category = serializers.PrimaryKeyRelatedField(
        queryset=PatientCategory.objects.filter(is_active=True), required=False, allow_null=True
    )
    contacts = PatientContactInputSerializer(many=True, required=False, default=list)
    addresses = PatientAddressInputSerializer(many=True, required=False, default=list)
    relationships = PatientRelationshipInputSerializer(many=True, required=False, default=list)
    identifiers = PatientIdentifierInputSerializer(many=True, required=False, default=list)
    consents = ConsentInputSerializer(many=True, required=False, default=list)

    def validate_name(self, value):
        if not normalize_name(value):
            raise serializers.ValidationError("Enter the patient's name without a title only.")
        return value.strip()

    def validate_dob(self, value):
        from django.utils import timezone

        if value > timezone.localdate():
            raise serializers.ValidationError("Date of birth cannot be in the future.")
        return value

    def validate_contacts(self, contacts):
        primary = [(item["kind"], item["belongs_to"]) for item in contacts if item["is_primary"]]
        if len(primary) != len(set(primary)):
            raise serializers.ValidationError("Only one primary contact per type and owner is allowed.")
        return contacts


class PatientContactOutputSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientContact
        fields = ("kind", "value", "belongs_to", "is_primary", "is_verified")


class PatientIdentifierOutputSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientIdentifier
        fields = ("kind", "issuer", "value_last4", "is_active")


class PatientOutputSerializer(serializers.ModelSerializer):
    registered_facility = serializers.CharField(source="registered_facility.code")
    category = serializers.CharField(source="category.name", allow_null=True)
    contacts = PatientContactOutputSerializer(many=True, read_only=True)
    identifiers = PatientIdentifierOutputSerializer(many=True, read_only=True)

    class Meta:
        model = Patient
        fields = (
            "id", "uhid", "registered_facility", "name", "name_local", "sex", "dob",
            "dob_is_estimated", "category", "status", "contacts", "identifiers", "created_at",
        )

    
class PatientSearchQuerySerializer(serializers.Serializer):
    """?q=A01-0012345-6, ?q=9800000001 or ?q=ram bahadur"""

    q = serializers.CharField(max_length=100)


class PatientSearchResultSerializer(serializers.ModelSerializer):
    """Just enough to pick the right person; the id (a UUID) is what booking needs."""

    class Meta:
        model = Patient
        fields = ("id", "uhid", "name", "name_local", "sex", "dob", "status")