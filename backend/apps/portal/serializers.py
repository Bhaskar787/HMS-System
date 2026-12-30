from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from apps.identity.models import PractitionerProfile
from apps.patients.models import Patient
from apps.scheduling.models import Appointment

from .models import PatientAccount




class PortalFreeSlotRangeQuerySerializer(serializers.Serializer):
    """A bounded forward availability window, interpreted in Nepal time."""

    practitioner_id = serializers.IntegerField(min_value=1)
    date_from = serializers.DateField()
    days = serializers.IntegerField(min_value=1, max_value=31, default=14)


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
    fee_npr = serializers.SerializerMethodField(help_text="Consultation fee in NPR (placeholder for now)")

    class Meta:
        model = PractitionerProfile
        fields = ("id", "name", "specialty", "department", "fee_npr")

    def get_fee_npr(self, obj) -> str:
        """Must match the fee on the appointment the patient then reserves."""
        return settings.DEMO_CONSULTATION_FEE_NPR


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
    demo_confirmation_enabled = serializers.SerializerMethodField()

    def get_demo_confirmation_enabled(self, obj) -> bool:
        if not hasattr(self, "_confirmation_available"):
            from .access import portal_capabilities
            self._confirmation_available = portal_capabilities()["online_confirmation_available"]
        return self._confirmation_available

    class Meta:
        model = Appointment
        fields = (
            "id", "status", "appointment_date", "start_at", "end_at", "doctor", "department",
            "channel", "hold_expires_at", "fee_npr", "cancel_reason", "created_at", "demo_confirmation_enabled",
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
