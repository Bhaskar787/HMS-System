from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from rest_framework import serializers

from apps.patients.models import Patient

from .models import PatientAccount


class _PasswordAndConsent(serializers.Serializer):
    password = serializers.CharField(write_only=True, style={"input_type": "password"})
    consent = serializers.BooleanField(help_text="Agreed to the privacy notice. Must be true.")

    def validate_password(self, value):
        validate_password(value)          # Django's rules: length, common passwords, ...
        return value

    def validate_consent(self, value):
        if value is not True:
            raise serializers.ValidationError("You must accept the privacy notice to continue.")
        return value


class PatientRegisterSerializer(_PasswordAndConsent):
    """New patient. Phone or email (or both) is required."""

    name = serializers.CharField(max_length=200)
    sex = serializers.ChoiceField(choices=Patient.Sex.choices)
    dob = serializers.DateField()
    phone = serializers.CharField(max_length=20, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)

    def validate_dob(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("Date of birth cannot be in the future.")
        return value

    def validate(self, data):
        if not data.get("phone") and not data.get("email"):
            raise serializers.ValidationError("Enter a phone number or an email.")
        return data


class PatientLinkSerializer(_PasswordAndConsent):
    """Already a patient (registered at the desk): UHID + a phone or email on the record."""

    uhid = serializers.CharField(max_length=30)
    login = serializers.CharField(max_length=120, help_text="Phone number or email")


class PatientLoginSerializer(serializers.Serializer):
    login = serializers.CharField(max_length=120, help_text="Phone number or email")
    password = serializers.CharField(write_only=True, style={"input_type": "password"})


class PatientMeSerializer(serializers.ModelSerializer):
    """What the logged-in patient sees about themselves."""

    uhid = serializers.CharField(source="patient.uhid")
    name = serializers.CharField(source="patient.name")
    sex = serializers.CharField(source="patient.sex")
    dob = serializers.DateField(source="patient.dob")

    class Meta:
        model = PatientAccount
        fields = ("uhid", "name", "sex", "dob", "phone", "email", "is_verified")


class PatientTokensSerializer(serializers.Serializer):
    access = serializers.CharField()
    refresh = serializers.CharField()
    account = PatientMeSerializer()