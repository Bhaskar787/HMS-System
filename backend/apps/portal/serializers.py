from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from rest_framework import serializers

from apps.identity.models import PractitionerProfile
from apps.patients.models import Patient
from apps.scheduling.models import Appointment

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


# --- choose doctor and book ---

class PortalDoctorSerializer(serializers.ModelSerializer):
    """What a patient sees about a doctor (no registration numbers or staff codes)."""

    name = serializers.CharField(source="staff.full_name")
    department = serializers.CharField(source="staff.department.name", default="")

    class Meta:
        model = PractitionerProfile
        fields = ("id", "name", "specialty", "department")


class PortalBookSerializer(serializers.Serializer):
    """Only the slot. The patient comes from the login, never from the request."""

    slot_id = serializers.IntegerField(min_value=1)


class PortalCancelSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True)


class PortalAppointmentSerializer(serializers.ModelSerializer):
    """One of my appointments, with names the patient understands."""

    start_at = serializers.DateTimeField(source="slot.start_at")
    end_at = serializers.DateTimeField(source="slot.end_at")
    doctor = serializers.CharField(source="practitioner.staff.full_name")
    department = serializers.CharField(source="slot.department.name")
    fee_npr = serializers.SerializerMethodField(help_text="Consultation fee in NPR (placeholder for now)")

    class Meta:
        model = Appointment
        fields = (
            "id", "status", "appointment_date", "start_at", "end_at", "doctor", "department",
            "channel", "hold_expires_at", "fee_npr", "cancel_reason", "created_at",
        )
        read_only_fields = fields

    def get_fee_npr(self, obj) -> str:
        """The fee is always the same for now, until we have real payment gateways."""
        return settings.DEMO_CONSULTATION_FEE_NPR


class PortalPaymentSerializer(serializers.Serializer):
    mode = serializers.CharField()
    amount_npr = serializers.CharField()


class PortalPaidSerializer(PortalAppointmentSerializer):
    """The appointment after paying, plus what was paid."""

    payment = serializers.SerializerMethodField()

    class Meta(PortalAppointmentSerializer.Meta):
        fields = PortalAppointmentSerializer.Meta.fields + ("payment",)
        read_only_fields = fields

    def get_payment(self, obj) -> dict:
        return {"mode": settings.PAYMENT_MODE, "amount_npr": settings.DEMO_CONSULTATION_FEE_NPR}