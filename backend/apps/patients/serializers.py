from django.core.exceptions import ValidationError as DjangoValidationError
from django.core.validators import EmailValidator
from rest_framework import serializers
from drf_spectacular.utils import extend_schema_field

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
from .uhid import is_valid_uhid

PATIENT_DIRECTORY_ORDERING = (
    "name", "-name", "uhid", "-uhid", "registration_date", "-registration_date",
    "date_of_birth", "-date_of_birth",
)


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
        fields = ("id", "kind", "value", "belongs_to", "is_primary", "is_verified", "is_current")


class PatientIdentifierOutputSerializer(serializers.ModelSerializer):
    class Meta:
        model = PatientIdentifier
        fields = ("id", "kind", "issuer", "value_last4", "is_active")


class PatientOutputSerializer(serializers.ModelSerializer):
    registered_facility = serializers.CharField(source="registered_facility.code")
    category = serializers.CharField(source="category.name", allow_null=True)
    category_id = serializers.IntegerField(read_only=True, allow_null=True)
    contacts = serializers.SerializerMethodField()
    identifiers = serializers.SerializerMethodField()
    addresses = serializers.SerializerMethodField()
    relationships = serializers.SerializerMethodField()

    class Meta:
        model = Patient
        fields = (
            "id", "uhid", "registered_facility", "name", "name_local", "sex", "dob",
            "dob_is_estimated", "category", "category_id", "status", "contacts", "identifiers",
            "addresses", "relationships", "created_at",
        )

    @extend_schema_field(PatientContactOutputSerializer(many=True))
    def get_contacts(self, patient):
        return PatientContactOutputSerializer([c for c in patient.contacts.all() if c.is_current], many=True).data

    @extend_schema_field(PatientIdentifierOutputSerializer(many=True))
    def get_identifiers(self, patient):
        return PatientIdentifierOutputSerializer([i for i in patient.identifiers.all() if i.is_active], many=True).data

    def get_addresses(self, patient) -> list[dict]:
        return [{
            "kind": address.kind,
            "province_id": address.province_id,
            "district_id": address.district_id,
            "local_level_id": address.local_level_id,
            "ward_no": address.ward_no,
            "street": address.street,
            "is_current": address.is_current,
        } for address in patient.addresses.all() if address.is_current]

    def get_relationships(self, patient) -> list[dict]:
        return [{
            "name": relationship.name,
            "phone": relationship.phone,
            "relation": relationship.relation,
            "is_guardian": relationship.is_guardian,
            "is_emergency_contact": relationship.is_emergency_contact,
            "related_uhid": relationship.related_patient.uhid if relationship.related_patient_id else None,
        } for relationship in patient.relationships.select_related("related_patient").all()]


class PatientUpdateSerializer(serializers.Serializer):
    """Fields staff may correct. UHID, status, restriction and identifiers are immutable here."""

    name = serializers.CharField(max_length=200, required=False)
    name_local = serializers.CharField(max_length=200, required=False, allow_blank=True)
    sex = serializers.ChoiceField(choices=Patient.Sex.choices, required=False)
    dob = serializers.DateField(required=False, allow_null=True)
    dob_is_estimated = serializers.BooleanField(required=False)
    category = serializers.PrimaryKeyRelatedField(
        queryset=PatientCategory.objects.filter(is_active=True), required=False, allow_null=True
    )

    def validate_name(self, value):
        if not normalize_name(value):
            raise serializers.ValidationError("Enter the patient's name without a title only.")
        return value.strip()

    def validate(self, attrs):
        if not attrs:
            raise serializers.ValidationError("Provide at least one field to update.")
        patient = self.instance
        resulting_status = patient.status
        resulting_dob = attrs.get("dob", patient.dob)
        if resulting_dob is None and resulting_status != Patient.Status.UNKNOWN:
            raise serializers.ValidationError({"dob": "Date of birth is required for this patient."})
        if resulting_dob is not None:
            from django.utils import timezone
            if resulting_dob > timezone.localdate():
                raise serializers.ValidationError({"dob": "Date of birth cannot be in the future."})
        return attrs

    def update(self, instance, validated_data):
        for field, value in validated_data.items():
            setattr(instance, field, value)
        instance.full_clean()
        instance.save()
        return instance

    
class PatientSearchQuerySerializer(serializers.Serializer):
    """?q=A01-0012345-6, ?q=9800000001 or ?q=ram bahadur"""

    q = serializers.CharField(max_length=100)
    page = serializers.IntegerField(min_value=1, required=False, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, required=False, default=20)


class PatientDirectoryQuerySerializer(serializers.Serializer):
    """Optional listing filters; q is retained as a compatibility alias."""

    page = serializers.IntegerField(min_value=1, required=False, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, required=False, default=20)
    search = serializers.CharField(max_length=100, required=False, allow_blank=True, trim_whitespace=True)
    q = serializers.CharField(max_length=100, required=False, allow_blank=True, trim_whitespace=True)
    uhid = serializers.CharField(max_length=20, required=False, allow_blank=True, trim_whitespace=True)
    gender = serializers.ChoiceField(choices=Patient.Sex.choices, required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)
    ordering = serializers.ChoiceField(
        choices=PATIENT_DIRECTORY_ORDERING,
        required=False,
        default="-registration_date",
    )

    def validate(self, attrs):
        unknown = set(self.initial_data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError({key: "Unsupported query parameter." for key in sorted(unknown)})
        if attrs.get("search") and attrs.get("q"):
            raise serializers.ValidationError({"search": "Use either search or q, not both."})
        if attrs.get("uhid"):
            normalized = attrs["uhid"].upper()
            if not is_valid_uhid(normalized):
                raise serializers.ValidationError({"uhid": "Enter a valid UHID for an exact match."})
            attrs["uhid"] = normalized
        if attrs.get("date_from") and attrs.get("date_to") and attrs["date_from"] > attrs["date_to"]:
            raise serializers.ValidationError({"date_from": "Start date must be on or before end date."})
        return attrs


class PatientSearchResultSerializer(serializers.ModelSerializer):
    """Just enough to pick the right person; the id (a UUID) is what booking needs."""

    class Meta:
        model = Patient
        fields = ("id", "uhid", "name", "name_local", "sex", "dob", "status")


class PatientDirectoryResultSerializer(serializers.ModelSerializer):
    """Directory-only identifying fields; direct contact details stay private."""

    registered_at = serializers.DateTimeField(source="created_at", read_only=True)
    primary_contact = serializers.SerializerMethodField()

    class Meta:
        model = Patient
        fields = ("id", "uhid", "name", "name_local", "sex", "dob", "status", "registered_at", "primary_contact")

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_primary_contact(self, patient):
        contacts = getattr(patient, "directory_primary_contacts", ())
        contact = next((row for row in contacts if row.kind == PatientContact.Kind.MOBILE), None)
        contact = contact or next(iter(contacts), None)
        if contact is None:
            return None
        digits = normalize_contact(contact.kind, contact.value)
        return f"•••• {digits[-4:]}" if len(digits) >= 4 else None


class PatientSearchPageResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    results = PatientSearchResultSerializer(many=True)


class PatientDirectoryPageResponseSerializer(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    page = serializers.IntegerField()
    page_size = serializers.IntegerField()
    results = PatientDirectoryResultSerializer(many=True)
