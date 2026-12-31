from rest_framework import serializers

from apps.billing.models import Invoice, Payer
from apps.billing.selectors import with_balances

from .models import (
    ClaimDocument,
    ClaimEvent,
    ClaimLine,
    EligibilityCheck,
    InsuranceClaim,
    InsuranceScheme,
    PatientPolicy,
    PreAuthorisation,
    RemittanceAdvice,
    RemittanceAllocation,
)
from .selectors import policy_cap_summary


class InsuranceSchemeSerializer(serializers.ModelSerializer):
    payer_id = serializers.UUIDField()
    payer_name = serializers.CharField(source="payer.name", read_only=True)

    class Meta:
        model = InsuranceScheme
        fields = (
            "id",
            "payer_id",
            "payer_name",
            "code",
            "name",
            "scheme_type",
            "annual_cap",
            "copay_percent",
            "waiting_period_days",
            "requires_preauth",
            "required_documents",
            "is_active",
        )
        read_only_fields = ("id", "payer_name")


class EligibilityCheckSerializer(serializers.ModelSerializer):
    checked_by_name = serializers.SerializerMethodField()

    class Meta:
        model = EligibilityCheck
        fields = ("id", "checked_at", "status", "source", "available_balance", "notes", "checked_by_name")

    def get_checked_by_name(self, obj) -> str:
        if obj.created_by_id is None:
            return ""
        p = getattr(obj.created_by, "staff_profile", None)
        return p.full_name if p else obj.created_by.username


class EligibilityCheckInputSerializer(serializers.Serializer):
    source = serializers.ChoiceField(choices=EligibilityCheck.Source.choices, default=EligibilityCheck.Source.MANUAL)
    status = serializers.ChoiceField(choices=EligibilityCheck.Status.choices, required=False, allow_null=True)
    available_balance = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class PatientPolicySerializer(serializers.ModelSerializer):
    patient_id = serializers.UUIDField()
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    scheme_id = serializers.UUIDField()
    scheme_name = serializers.CharField(source="scheme.name", read_only=True)
    scheme_code = serializers.CharField(source="scheme.code", read_only=True)
    payer_name = serializers.CharField(source="scheme.payer.name", read_only=True)
    cap_summary = serializers.SerializerMethodField()
    latest_eligibility = serializers.SerializerMethodField()

    class Meta:
        model = PatientPolicy
        fields = (
            "id",
            "patient_id",
            "patient_name",
            "patient_uhid",
            "scheme_id",
            "scheme_name",
            "scheme_code",
            "payer_name",
            "policy_number",
            "member_id",
            "valid_from",
            "valid_to",
            "annual_limit_override",
            "is_active",
            "notes",
            "cap_summary",
            "latest_eligibility",
        )

    def get_cap_summary(self, obj) -> dict:
        return policy_cap_summary(obj)

    def get_latest_eligibility(self, obj) -> dict | None:
        check = obj.eligibility_checks.first()
        return EligibilityCheckSerializer(check).data if check else None


class PatientPolicyInputSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    scheme_id = serializers.UUIDField()
    policy_number = serializers.CharField(max_length=60)
    member_id = serializers.CharField(max_length=60)
    valid_from = serializers.DateField()
    valid_to = serializers.DateField()
    annual_limit_override = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    is_active = serializers.BooleanField(required=False, default=True)
    notes = serializers.CharField(required=False, allow_blank=True, default="")


class PreAuthorisationSerializer(serializers.ModelSerializer):
    patient_id = serializers.UUIDField()
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    policy_number = serializers.CharField(source="policy.policy_number", read_only=True)
    scheme_name = serializers.CharField(source="policy.scheme.name", read_only=True)

    class Meta:
        model = PreAuthorisation
        fields = (
            "id",
            "number",
            "fiscal_year",
            "patient_id",
            "patient_name",
            "patient_uhid",
            "policy_id",
            "policy_number",
            "scheme_name",
            "admission_id",
            "encounter_id",
            "requested_amount",
            "approved_amount",
            "diagnosis_summary",
            "procedure_summary",
            "justification",
            "status",
            "reference_number",
            "valid_until",
            "decision_note",
            "decided_at",
            "created_at",
        )


class PreAuthorisationCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    policy_id = serializers.UUIDField()
    admission_id = serializers.UUIDField(required=False, allow_null=True)
    encounter_id = serializers.UUIDField(required=False, allow_null=True)
    requested_amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    diagnosis_summary = serializers.CharField(max_length=300)
    procedure_summary = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    justification = serializers.CharField()


class PreAuthorisationDecisionSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[
            PreAuthorisation.Status.APPROVED,
            PreAuthorisation.Status.REJECTED,
            PreAuthorisation.Status.EXPIRED,
        ]
    )
    approved_amount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    reference_number = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    valid_until = serializers.DateField(required=False, allow_null=True)
    decision_note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class ClaimLineSerializer(serializers.ModelSerializer):
    invoice_number = serializers.CharField(source="invoice.number", read_only=True)

    class Meta:
        model = ClaimLine
        fields = (
            "id",
            "invoice_id",
            "invoice_number",
            "description",
            "gross_amount",
            "copay_amount",
            "claimed_amount",
            "approved_amount",
            "disallowed_amount",
        )


class ClaimDocumentSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClaimDocument
        fields = ("id", "document_type", "title", "reference", "notes", "created_at")


class ClaimDocumentInputSerializer(serializers.Serializer):
    document_type = serializers.CharField(max_length=60)
    title = serializers.CharField(max_length=200)
    reference = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class ClaimEventSerializer(serializers.ModelSerializer):
    actor_name = serializers.SerializerMethodField()

    class Meta:
        model = ClaimEvent
        fields = ("id", "event_type", "note", "amount", "payload", "actor_name", "created_at")

    def get_actor_name(self, obj) -> str:
        if obj.created_by_id is None:
            return ""
        p = getattr(obj.created_by, "staff_profile", None)
        return p.full_name if p else obj.created_by.username


class InsuranceClaimSerializer(serializers.ModelSerializer):
    patient_id = serializers.UUIDField()
    patient_name = serializers.CharField(source="patient.name", read_only=True)
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    policy_number = serializers.CharField(source="policy.policy_number", read_only=True)
    scheme_name = serializers.CharField(source="policy.scheme.name", read_only=True)
    payer_id = serializers.UUIDField(source="policy.scheme.payer_id", read_only=True)
    payer_name = serializers.CharField(source="policy.scheme.payer.name", read_only=True)
    required_documents = serializers.JSONField(source="policy.scheme.required_documents", read_only=True)
    lines = ClaimLineSerializer(many=True, read_only=True)
    documents = ClaimDocumentSerializer(many=True, read_only=True)
    events = ClaimEventSerializer(many=True, read_only=True)

    class Meta:
        model = InsuranceClaim
        fields = (
            "id",
            "number",
            "fiscal_year",
            "patient_id",
            "patient_name",
            "patient_uhid",
            "policy_id",
            "policy_number",
            "scheme_name",
            "payer_id",
            "payer_name",
            "required_documents",
            "pre_authorisation_id",
            "status",
            "version",
            "gross_amount",
            "copay_amount",
            "claimed_amount",
            "approved_amount",
            "disallowed_amount",
            "remitted_amount",
            "submitted_at",
            "adjudicated_at",
            "payer_reference",
            "adjudication_note",
            "created_at",
            "lines",
            "documents",
            "events",
        )


class ClaimCreateSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    policy_id = serializers.UUIDField()
    invoice_ids = serializers.ListField(child=serializers.UUIDField(), allow_empty=False)
    pre_authorisation_id = serializers.UUIDField(required=False, allow_null=True)
    documents = ClaimDocumentInputSerializer(many=True, required=False)


class ClaimNoteSerializer(serializers.Serializer):
    note = serializers.CharField(required=False, allow_blank=True, default="")


class ClaimAdjudicateSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=[
            InsuranceClaim.Status.APPROVED,
            InsuranceClaim.Status.PARTIALLY_APPROVED,
            InsuranceClaim.Status.REJECTED,
        ]
    )
    approved_amount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, allow_null=True)
    payer_reference = serializers.CharField(max_length=80, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class RemittanceAllocationInputSerializer(serializers.Serializer):
    claim_id = serializers.UUIDField()
    invoice_id = serializers.UUIDField(required=False, allow_null=True)
    settled_amount = serializers.DecimalField(max_digits=14, decimal_places=2)
    disallowed_amount = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, default=0)
    tds_withheld = serializers.DecimalField(max_digits=14, decimal_places=2, required=False, default=0)


class RemittanceCreateSerializer(serializers.Serializer):
    payer_id = serializers.UUIDField()
    reference_number = serializers.CharField(max_length=80)
    received_date = serializers.DateField()
    allocations = RemittanceAllocationInputSerializer(many=True, allow_empty=False)
    notes = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class RemittanceAllocationSerializer(serializers.ModelSerializer):
    claim_number = serializers.CharField(source="claim.number", read_only=True)
    invoice_number = serializers.CharField(source="invoice.number", read_only=True)
    receipt_number = serializers.CharField(source="billing_receipt.number", read_only=True, default="")

    class Meta:
        model = RemittanceAllocation
        fields = (
            "id",
            "claim_id",
            "claim_number",
            "invoice_id",
            "invoice_number",
            "settled_amount",
            "disallowed_amount",
            "tds_withheld",
            "net_amount",
            "receipt_number",
        )


class RemittanceAdviceSerializer(serializers.ModelSerializer):
    payer_name = serializers.CharField(source="payer.name", read_only=True)
    allocations = RemittanceAllocationSerializer(many=True, read_only=True)

    class Meta:
        model = RemittanceAdvice
        fields = (
            "id",
            "advice_number",
            "fiscal_year",
            "payer_id",
            "payer_name",
            "reference_number",
            "received_date",
            "gross_settled",
            "disallowed_amount",
            "tds_withheld",
            "net_received",
            "notes",
            "created_at",
            "allocations",
        )


class ClaimsPayerOptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Payer
        fields = ("id", "code", "name", "kind", "is_active")


class EligibleInvoiceSerializer(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.CharField()
    patient_id = serializers.UUIDField()
    patient_name = serializers.CharField()
    patient_uhid = serializers.CharField()
    total = serializers.DecimalField(max_digits=14, decimal_places=2)
    credited = serializers.DecimalField(max_digits=14, decimal_places=2)
    balance = serializers.DecimalField(max_digits=14, decimal_places=2)
    finalised_at = serializers.DateTimeField()


class PayerAgeingSerializer(serializers.Serializer):
    as_of = serializers.DateField()
    totals = serializers.DictField()
    payers = serializers.ListField(child=serializers.DictField())
