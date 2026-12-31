from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import (
    AboGroup,
    BloodBankSettings,
    BloodComponent,
    BloodDonation,
    BloodDonor,
    BloodIssue,
    BloodRequest,
    ComponentType,
    CrossMatch,
    DonorScreening,
    RhFactor,
    TransfusionReaction,
    TransfusionRecord,
)


class BloodBankSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = BloodBankSettings
        fields = (
            "min_haemoglobin_g_dl",
            "min_weight_kg",
            "min_donation_interval_days",
            "crossmatch_validity_hours",
        )


class DonorScreeningSerializer(serializers.ModelSerializer):
    screened_by_username = serializers.CharField(source="screened_by.username", read_only=True)

    class Meta:
        model = DonorScreening
        fields = (
            "id",
            "donor_id",
            "screened_at",
            "haemoglobin_g_dl",
            "bp_systolic",
            "bp_diastolic",
            "weight_kg",
            "questionnaire_passed",
            "passed",
            "deferred_reason",
            "defer_until",
            "screened_by_username",
        )


class DonorScreeningInputSerializer(serializers.Serializer):
    haemoglobin_g_dl = serializers.DecimalField(max_digits=5, decimal_places=2)
    bp_systolic = serializers.IntegerField(min_value=1)
    bp_diastolic = serializers.IntegerField(min_value=1)
    weight_kg = serializers.DecimalField(max_digits=5, decimal_places=2)
    questionnaire_passed = serializers.BooleanField()
    passed = serializers.BooleanField()
    deferred_reason = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    defer_until = serializers.DateField(required=False, allow_null=True, default=None)
    permanent_deferral = serializers.BooleanField(required=False, default=False)


class BloodDonorSerializer(serializers.ModelSerializer):
    latest_screening = serializers.SerializerMethodField()

    class Meta:
        model = BloodDonor
        fields = (
            "id",
            "donor_code",
            "full_name",
            "phone",
            "abo_group",
            "rh_factor",
            "date_of_birth",
            "age_years",
            "deferral_status",
            "deferred_until",
            "deferral_reason",
            "last_donation_date",
            "latest_screening",
        )

    @extend_schema_field(DonorScreeningSerializer(allow_null=True))
    def get_latest_screening(self, obj):
        first = obj.screenings.first()
        return DonorScreeningSerializer(first).data if first else None


class BloodDonorInputSerializer(serializers.Serializer):
    full_name = serializers.CharField(max_length=200)
    phone = serializers.CharField(max_length=30)
    abo_group = serializers.ChoiceField(choices=AboGroup.choices)
    rh_factor = serializers.ChoiceField(choices=RhFactor.choices)
    date_of_birth = serializers.DateField(required=False, allow_null=True, default=None)
    age_years = serializers.IntegerField(min_value=1, max_value=120, required=False, allow_null=True, default=None)


class BloodComponentSerializer(serializers.ModelSerializer):
    unit_number = serializers.CharField(source="donation.unit_number", read_only=True)
    tti_status = serializers.CharField(source="donation.tti_status", read_only=True)

    class Meta:
        model = BloodComponent
        fields = (
            "id",
            "donation_id",
            "unit_number",
            "tti_status",
            "component_code",
            "component_type",
            "abo_group",
            "rh_factor",
            "volume_ml",
            "expires_at",
            "status",
            "discard_reason",
            "discarded_at",
        )


class ComponentSeedInputSerializer(serializers.Serializer):
    component_type = serializers.ChoiceField(choices=ComponentType.choices)
    volume_ml = serializers.IntegerField(min_value=1)
    expires_at = serializers.DateTimeField()


class BloodDonationSerializer(serializers.ModelSerializer):
    donor_code = serializers.CharField(source="donor.donor_code", read_only=True)
    donor_name = serializers.CharField(source="donor.full_name", read_only=True)
    components = BloodComponentSerializer(many=True, read_only=True)

    class Meta:
        model = BloodDonation
        fields = (
            "id",
            "unit_number",
            "donor_id",
            "donor_code",
            "donor_name",
            "screening_id",
            "collection_date",
            "volume_ml",
            "abo_group",
            "rh_factor",
            "hiv_status",
            "hbv_status",
            "hcv_status",
            "syphilis_status",
            "malaria_status",
            "tti_status",
            "tti_screened_at",
            "components",
        )


class CollectDonationInputSerializer(serializers.Serializer):
    donor_id = serializers.UUIDField()
    screening_id = serializers.UUIDField()
    volume_ml = serializers.IntegerField(min_value=1)
    collection_date = serializers.DateTimeField(required=False, allow_null=True, default=None)
    components = ComponentSeedInputSerializer(many=True, required=False, default=list)


class TtiScreeningInputSerializer(serializers.Serializer):
    hiv_status = serializers.ChoiceField(choices=BloodDonation.MarkerResult.choices)
    hbv_status = serializers.ChoiceField(choices=BloodDonation.MarkerResult.choices)
    hcv_status = serializers.ChoiceField(choices=BloodDonation.MarkerResult.choices)
    syphilis_status = serializers.ChoiceField(choices=BloodDonation.MarkerResult.choices)
    malaria_status = serializers.ChoiceField(choices=BloodDonation.MarkerResult.choices)
    release_on_clear = serializers.BooleanField(required=False, default=True)


class RegisterComponentInputSerializer(serializers.Serializer):
    donation_id = serializers.UUIDField()
    component_type = serializers.ChoiceField(choices=ComponentType.choices)
    volume_ml = serializers.IntegerField(min_value=1)
    expires_at = serializers.DateTimeField()


class DiscardComponentInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class CrossMatchSerializer(serializers.ModelSerializer):
    component_code = serializers.CharField(source="component.component_code", read_only=True)
    tested_by_username = serializers.CharField(source="tested_by.username", read_only=True)

    class Meta:
        model = CrossMatch
        fields = (
            "id",
            "blood_request_id",
            "component_id",
            "component_code",
            "major_compatible",
            "minor_compatible",
            "compatibility_result",
            "tested_by_username",
            "tested_at",
            "expires_at",
            "is_active",
        )


class TransfusionReactionSerializer(serializers.ModelSerializer):
    reported_by_username = serializers.CharField(source="reported_by.username", read_only=True)

    class Meta:
        model = TransfusionReaction
        fields = (
            "id",
            "severity",
            "reaction_type",
            "symptoms",
            "action_taken",
            "occurred_at",
            "reported_by_username",
        )


class TransfusionRecordSerializer(serializers.ModelSerializer):
    reactions = TransfusionReactionSerializer(many=True, read_only=True)

    class Meta:
        model = TransfusionRecord
        fields = (
            "id",
            "issue_id",
            "started_at",
            "ended_at",
            "pre_vitals",
            "during_vitals",
            "post_vitals",
            "status",
            "reactions",
        )


class BloodIssueSerializer(serializers.ModelSerializer):
    component_code = serializers.CharField(source="component.component_code", read_only=True)
    component_type = serializers.CharField(source="component.component_type", read_only=True)
    issued_by_username = serializers.CharField(source="issued_by.username", read_only=True)
    transfusion = TransfusionRecordSerializer(read_only=True)

    class Meta:
        model = BloodIssue
        fields = (
            "id",
            "issue_number",
            "blood_request_id",
            "component_id",
            "component_code",
            "component_type",
            "crossmatch_id",
            "issued_by_username",
            "issued_to",
            "issued_at",
            "transfusion",
        )


class BloodRequestSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    crossmatches = CrossMatchSerializer(many=True, read_only=True)
    issues = BloodIssueSerializer(many=True, read_only=True)

    class Meta:
        model = BloodRequest
        fields = (
            "id",
            "request_number",
            "patient_id",
            "patient_uhid",
            "patient_name",
            "encounter_id",
            "admission_id",
            "department_id",
            "component_type",
            "units_requested",
            "units_issued",
            "urgency",
            "patient_abo",
            "patient_rh",
            "indication",
            "status",
            "cancel_reason",
            "created_at",
            "crossmatches",
            "issues",
        )


class BloodRequestInputSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    component_type = serializers.ChoiceField(choices=ComponentType.choices)
    units_requested = serializers.IntegerField(min_value=1)
    urgency = serializers.ChoiceField(choices=BloodRequest.Urgency.choices, default=BloodRequest.Urgency.ROUTINE)
    patient_abo = serializers.ChoiceField(choices=AboGroup.choices)
    patient_rh = serializers.ChoiceField(choices=RhFactor.choices)
    indication = serializers.CharField(required=False, allow_blank=True, default="")
    encounter_id = serializers.IntegerField(required=False, allow_null=True, default=None)
    admission_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    department_id = serializers.IntegerField(required=False, allow_null=True, default=None)


class CancelRequestInputSerializer(serializers.Serializer):
    reason = serializers.CharField(max_length=300)


class CrossMatchInputSerializer(serializers.Serializer):
    component_id = serializers.UUIDField()
    major_compatible = serializers.BooleanField()
    minor_compatible = serializers.BooleanField()
    expires_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class IssueUnitInputSerializer(serializers.Serializer):
    crossmatch_id = serializers.UUIDField()
    issued_to = serializers.CharField(max_length=200)


class StartTransfusionInputSerializer(serializers.Serializer):
    pre_vitals = serializers.JSONField(required=False, default=dict)
    started_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class CompleteTransfusionInputSerializer(serializers.Serializer):
    during_vitals = serializers.JSONField(required=False, allow_null=True, default=None)
    post_vitals = serializers.JSONField(required=False, allow_null=True, default=None)
    stopped_due_to_reaction = serializers.BooleanField(required=False, default=False)
    ended_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class ReactionInputSerializer(serializers.Serializer):
    severity = serializers.ChoiceField(choices=TransfusionReaction.Severity.choices)
    reaction_type = serializers.CharField(max_length=120)
    symptoms = serializers.CharField()
    action_taken = serializers.CharField()
    stop_transfusion = serializers.BooleanField(required=False, default=False)
    occurred_at = serializers.DateTimeField(required=False, allow_null=True, default=None)


class ExpiryAlertItemSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    component_code = serializers.CharField()
    component_type = serializers.CharField()
    abo_group = serializers.CharField()
    rh_factor = serializers.CharField()
    status = serializers.CharField()
    expires_at = serializers.CharField()


class ExpiryAlertsSerializer(serializers.Serializer):
    expired = ExpiryAlertItemSerializer(many=True)
    days_7 = ExpiryAlertItemSerializer(many=True)
    days_14 = ExpiryAlertItemSerializer(many=True)
    days_30 = ExpiryAlertItemSerializer(many=True)
