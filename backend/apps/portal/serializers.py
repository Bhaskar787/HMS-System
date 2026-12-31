from django.conf import settings
from django.utils import timezone
from rest_framework import serializers

from apps.identity.models import PractitionerProfile
from apps.patients.models import Patient
from apps.scheduling.models import Appointment

from .models import PatientAccount, RecordShareLink, TeleconsultSession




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
    teleconsult_status = serializers.SerializerMethodField()
    teleconsult_can_join = serializers.SerializerMethodField()

    def get_demo_confirmation_enabled(self, obj) -> bool:
        if not hasattr(self, "_confirmation_available"):
            from .access import portal_capabilities
            self._confirmation_available = portal_capabilities()["online_confirmation_available"]
        return self._confirmation_available

    def get_teleconsult_status(self, obj) -> str | None:
        session = getattr(obj, "teleconsult_session", None)
        return session.status if session else None

    def get_teleconsult_can_join(self, obj) -> bool:
        session = getattr(obj, "teleconsult_session", None)
        if not session:
            return False
        from .p3_services import teleconsult_state
        can_join, _, _ = teleconsult_state(session)
        return can_join

    class Meta:
        model = Appointment
        fields = (
            "id", "status", "appointment_date", "start_at", "end_at", "doctor", "department",
            "channel", "hold_expires_at", "fee_npr", "cancel_reason", "created_at", "demo_confirmation_enabled",
            "teleconsult_status", "teleconsult_can_join",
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


# --- P3 Portal additions ---

class PortalGatewaySerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    is_enabled = serializers.BooleanField()


class PortalInvoiceSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    kind = serializers.CharField()
    finalised_at = serializers.DateTimeField(allow_null=True)
    total = serializers.CharField()
    credited = serializers.CharField()
    paid = serializers.CharField()
    balance = serializers.CharField()


class PortalActiveAdmissionSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    admitted_at = serializers.DateTimeField()


class PortalReceiptSummarySerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    kind = serializers.CharField()
    amount = serializers.CharField()
    to_invoice = serializers.CharField()
    to_deposit = serializers.CharField()
    invoice_number = serializers.CharField()
    note = serializers.CharField()
    created_at = serializers.DateTimeField()


class PortalBillingOverviewSerializer(serializers.Serializer):
    billing_enabled = serializers.BooleanField()
    deposits_enabled = serializers.BooleanField()
    online_payments_enabled = serializers.BooleanField()
    payment_mode = serializers.CharField()
    gateways = PortalGatewaySerializer(many=True)
    deposit_balance = serializers.CharField()
    deposit_available = serializers.CharField()
    active_admission = PortalActiveAdmissionSerializer(allow_null=True)
    invoices = PortalInvoiceSummarySerializer(many=True)
    receipts = PortalReceiptSummarySerializer(many=True)


class PortalOnlineInvoicePaymentInputSerializer(serializers.Serializer):
    gateway = serializers.ChoiceField(choices=[("esewa", "eSewa"), ("khalti", "Khalti"), ("fonepay", "Fonepay")])
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)


class PortalDepositTopupInputSerializer(serializers.Serializer):
    gateway = serializers.ChoiceField(choices=[("esewa", "eSewa"), ("khalti", "Khalti"), ("fonepay", "Fonepay")])
    amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    note = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


class PortalQueueTokenSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    token = serializers.CharField()
    status = serializers.CharField()
    status_text = serializers.CharField()
    department = serializers.CharField()
    doctor = serializers.CharField()
    room = serializers.CharField()
    session_date = serializers.DateField()
    session_start_at = serializers.DateTimeField()
    session_end_at = serializers.DateTimeField()
    now_serving = serializers.CharField(allow_null=True)
    people_ahead = serializers.IntegerField(allow_null=True)
    estimated_wait_minutes = serializers.IntegerField(allow_null=True)
    checked_at = serializers.DateTimeField()


class TeleconsultDetailSerializer(serializers.Serializer):
    appointment_id = serializers.IntegerField()
    status = serializers.ChoiceField(choices=TeleconsultSession.Status.choices)
    can_join = serializers.BooleanField()
    join_opens_at = serializers.DateTimeField()
    join_closes_at = serializers.DateTimeField()
    teleconsult_url = serializers.URLField(allow_null=True)


class TeleconsultConfigureInputSerializer(serializers.Serializer):
    teleconsult_url = serializers.URLField(max_length=500)
    status = serializers.ChoiceField(choices=TeleconsultSession.Status.choices, default=TeleconsultSession.Status.SCHEDULED)
    join_window_minutes_before = serializers.IntegerField(min_value=0, max_value=180, default=15)
    join_window_minutes_after = serializers.IntegerField(min_value=0, max_value=240, default=30)


class RecordShareLinkSerializer(serializers.ModelSerializer):
    is_active = serializers.SerializerMethodField()

    class Meta:
        model = RecordShareLink
        fields = (
            "id", "token_prefix", "scope", "recipient_label", "expires_at",
            "revoked_at", "access_count", "last_accessed_at", "is_active", "created_at",
        )

    def get_is_active(self, obj) -> bool:
        if isinstance(obj, dict):
            return bool(obj.get("is_active"))
        return obj.revoked_at is None and obj.expires_at > timezone.now()


class RecordShareLinkCreatedSerializer(RecordShareLinkSerializer):
    share_token = serializers.CharField()
    share_path = serializers.CharField()

    class Meta(RecordShareLinkSerializer.Meta):
        fields = RecordShareLinkSerializer.Meta.fields + ("share_token", "share_path")


class RecordShareLinkCreateInputSerializer(serializers.Serializer):
    scope = serializers.ChoiceField(choices=RecordShareLink.Scope.choices)
    expires_in_hours = serializers.IntegerField(min_value=1, max_value=72, default=24)
    recipient_label = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")


class SharedPatientSummarySerializer(serializers.Serializer):
    name = serializers.CharField()
    uhid = serializers.CharField()
    sex = serializers.CharField()
    dob = serializers.DateField()


class SharedRecordPayloadSerializer(serializers.Serializer):
    scope = serializers.ChoiceField(choices=RecordShareLink.Scope.choices)
    recipient_label = serializers.CharField()
    expires_at = serializers.DateTimeField()
    patient = SharedPatientSummarySerializer()
    encounters = serializers.ListField(child=serializers.DictField())
    reports = serializers.ListField(child=serializers.DictField())
