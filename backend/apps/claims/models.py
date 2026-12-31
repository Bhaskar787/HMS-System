import uuid
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel
from apps.core.tenant_context import TenantScopedManagerMixin
from apps.stores.models import TenantOwnedMixin


def filled(name: str) -> Q:
    return ~Q(**{name: ""})


def money(**extra):
    return models.DecimalField(max_digits=14, decimal_places=2, **extra)


class ClaimsRecord(TenantOwnedMixin, AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class AppendOnlyQuerySet(models.QuerySet):
    def _refuse(self, *args, **kwargs):
        raise AppendOnlyError("This claims history record is append-only.")

    update = delete = bulk_create = bulk_update = _refuse


class AppendOnlyManager(TenantScopedManagerMixin, models.Manager.from_queryset(AppendOnlyQuerySet)):
    pass


class AppendOnlyClaimsRecord(ClaimsRecord):
    objects = AppendOnlyManager()
    unscoped = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("This claims history record is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("This claims history record is append-only.")


class InsuranceScheme(ClaimsRecord):
    """Facility-configured insurance scheme / contract linked to a billing.Payer.
    All caps, co-pay percentages, waiting periods and required documents are facility-configured."""

    class SchemeType(models.TextChoices):
        HIB = "hib", "Health Insurance Board (HIB)"
        SSF = "ssf", "Social Security Fund (SSF)"
        CORPORATE = "corporate", "Corporate / Employer"
        OTHER = "other", "Other scheme"

    payer = models.ForeignKey("billing.Payer", on_delete=models.PROTECT, related_name="schemes")
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=160)
    scheme_type = models.CharField(max_length=16, choices=SchemeType.choices, default=SchemeType.OTHER)
    annual_cap = money(null=True, blank=True, help_text="Empty means no configured cap.")
    copay_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0.00"))
    waiting_period_days = models.PositiveIntegerField(default=0)
    requires_preauth = models.BooleanField(default=False)
    required_documents = models.JSONField(default=list, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="claims_scheme_code_unique"),
            models.CheckConstraint(condition=filled("code") & filled("name"), name="claims_scheme_named"),
            models.CheckConstraint(
                condition=Q(annual_cap__isnull=True) | Q(annual_cap__gte=0), name="claims_scheme_cap_nonneg"
            ),
            models.CheckConstraint(
                condition=Q(copay_percent__gte=0, copay_percent__lte=100), name="claims_scheme_copay_range"
            ),
        ]


class PatientPolicy(ClaimsRecord):
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="insurance_policies")
    scheme = models.ForeignKey(InsuranceScheme, on_delete=models.PROTECT, related_name="policies")
    policy_number = models.CharField(max_length=60)
    member_id = models.CharField(max_length=60)
    valid_from = models.DateField()
    valid_to = models.DateField()
    annual_limit_override = money(null=True, blank=True)
    is_active = models.BooleanField(default=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-valid_to", "policy_number"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "scheme", "policy_number"], name="claims_policy_number_unique"
            ),
            models.CheckConstraint(condition=Q(valid_to__gte=F("valid_from")), name="claims_policy_dates_valid"),
            models.CheckConstraint(
                condition=filled("policy_number") & filled("member_id"), name="claims_policy_named"
            ),
            models.CheckConstraint(
                condition=Q(annual_limit_override__isnull=True) | Q(annual_limit_override__gte=0),
                name="claims_policy_limit_nonneg",
            ),
        ]
        indexes = [models.Index(fields=["facility", "patient", "is_active"], name="claims_policy_patient_idx")]


class EligibilityCheck(AppendOnlyClaimsRecord):
    """Append-only log of facility-entered or simulated policy eligibility checks (no external network calls)."""

    class Status(models.TextChoices):
        ELIGIBLE = "eligible", "Eligible"
        INELIGIBLE = "ineligible", "Ineligible"
        PENDING_VERIFICATION = "pending_verification", "Pending verification"

    class Source(models.TextChoices):
        MANUAL = "manual", "Manual verification"
        SIMULATED = "simulated_check", "Local simulated check"

    policy = models.ForeignKey(PatientPolicy, on_delete=models.PROTECT, related_name="eligibility_checks")
    checked_at = models.DateTimeField()
    status = models.CharField(max_length=24, choices=Status.choices)
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.MANUAL)
    available_balance = money(null=True, blank=True)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-checked_at", "-created_at"]


class PreAuthorisation(ClaimsRecord):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    OPEN = (Status.REQUESTED,)

    number = models.CharField(max_length=40, editable=False)
    fiscal_year = models.CharField(max_length=7, editable=False)
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="pre_authorisations")
    policy = models.ForeignKey(PatientPolicy, on_delete=models.PROTECT, related_name="pre_authorisations")
    admission = models.ForeignKey(
        "ipd.Admission", null=True, blank=True, on_delete=models.PROTECT, related_name="pre_authorisations"
    )
    encounter = models.ForeignKey(
        "emr.Encounter", null=True, blank=True, on_delete=models.PROTECT, related_name="pre_authorisations"
    )
    requested_amount = money()
    approved_amount = money(null=True, blank=True)
    diagnosis_summary = models.CharField(max_length=300)
    procedure_summary = models.CharField(max_length=300, blank=True)
    justification = models.TextField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REQUESTED)
    reference_number = models.CharField(max_length=80, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="claims_preauth_number_unique"),
            models.CheckConstraint(condition=Q(requested_amount__gt=0), name="claims_preauth_req_positive"),
            models.CheckConstraint(
                condition=Q(approved_amount__isnull=True) | Q(approved_amount__gte=0),
                name="claims_preauth_app_nonneg",
            ),
            models.CheckConstraint(
                condition=filled("diagnosis_summary") & filled("justification"), name="claims_preauth_documented"
            ),
        ]


class InsuranceClaim(ClaimsRecord):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        APPROVED = "approved", "Approved"
        PARTIALLY_APPROVED = "partially_approved", "Partially approved"
        REJECTED = "rejected", "Rejected"
        APPEALED = "appealed", "Appealed"
        SETTLED = "settled", "Settled"

    OPEN = (Status.DRAFT, Status.SUBMITTED, Status.APPEALED)
    RECEIVABLE = (Status.SUBMITTED, Status.APPROVED, Status.PARTIALLY_APPROVED, Status.APPEALED)

    number = models.CharField(max_length=40, blank=True, editable=False)
    fiscal_year = models.CharField(max_length=7, blank=True, editable=False)
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="insurance_claims")
    policy = models.ForeignKey(PatientPolicy, on_delete=models.PROTECT, related_name="claims")
    pre_authorisation = models.ForeignKey(
        PreAuthorisation, null=True, blank=True, on_delete=models.PROTECT, related_name="claims"
    )
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    version = models.PositiveIntegerField(default=1)

    gross_amount = money(default=Decimal("0.00"))
    copay_amount = money(default=Decimal("0.00"))
    claimed_amount = money(default=Decimal("0.00"))
    approved_amount = money(default=Decimal("0.00"))
    disallowed_amount = money(default=Decimal("0.00"))
    remitted_amount = money(default=Decimal("0.00"))

    submitted_at = models.DateTimeField(null=True, blank=True)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    adjudicated_at = models.DateTimeField(null=True, blank=True)
    adjudicated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    payer_reference = models.CharField(max_length=80, blank=True)
    adjudication_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "number"], condition=filled("number"), name="claims_claim_number_unique"
            ),
            models.CheckConstraint(
                condition=Q(
                    gross_amount__gte=0,
                    copay_amount__gte=0,
                    claimed_amount__gte=0,
                    approved_amount__gte=0,
                    disallowed_amount__gte=0,
                    remitted_amount__gte=0,
                ),
                name="claims_amounts_nonneg",
            ),
            models.CheckConstraint(
                condition=Q(status="draft", number="") | (~Q(status="draft") & filled("number")),
                name="claims_submitted_has_number",
            ),
        ]
        indexes = [
            models.Index(fields=["facility", "status", "-submitted_at"], name="claims_claim_status_idx"),
            models.Index(fields=["patient", "status"], name="claims_claim_patient_idx"),
        ]


class ClaimLine(ClaimsRecord):
    claim = models.ForeignKey(InsuranceClaim, on_delete=models.CASCADE, related_name="lines")
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.PROTECT, related_name="claim_lines")
    invoice_line = models.ForeignKey(
        "billing.InvoiceLine", null=True, blank=True, on_delete=models.PROTECT, related_name="claim_lines"
    )
    description = models.CharField(max_length=250)
    gross_amount = money(default=Decimal("0.00"))
    copay_amount = money(default=Decimal("0.00"))
    claimed_amount = money(default=Decimal("0.00"))
    approved_amount = money(default=Decimal("0.00"))
    disallowed_amount = money(default=Decimal("0.00"))

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(gross_amount__gte=0, copay_amount__gte=0, claimed_amount__gte=0),
                name="claims_line_amounts_nonneg",
            ),
        ]


class ClaimDocument(ClaimsRecord):
    claim = models.ForeignKey(InsuranceClaim, on_delete=models.CASCADE, related_name="documents")
    document_type = models.CharField(max_length=60)
    title = models.CharField(max_length=200)
    reference = models.CharField(max_length=120, blank=True)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.CheckConstraint(
                condition=filled("document_type") & filled("title"), name="claims_doc_named"
            ),
        ]


class ClaimEvent(AppendOnlyClaimsRecord):
    class EventType(models.TextChoices):
        CREATED = "created", "Draft created"
        SUBMITTED = "submitted", "Submitted to payer"
        APPROVED = "approved", "Approved"
        PARTIALLY_APPROVED = "partially_approved", "Partially approved"
        REJECTED = "rejected", "Rejected"
        APPEALED = "appealed", "Appealed"
        RESUBMITTED = "resubmitted", "Resubmitted"
        REMITTED = "remitted", "Remittance recorded"

    claim = models.ForeignKey(InsuranceClaim, on_delete=models.PROTECT, related_name="events")
    event_type = models.CharField(max_length=24, choices=EventType.choices)
    note = models.TextField(blank=True)
    amount = money(null=True, blank=True)
    payload = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["created_at", "id"]


class RemittanceAdvice(AppendOnlyClaimsRecord):
    advice_number = models.CharField(max_length=40, editable=False)
    fiscal_year = models.CharField(max_length=7, editable=False)
    payer = models.ForeignKey("billing.Payer", on_delete=models.PROTECT, related_name="remittances")
    reference_number = models.CharField(max_length=80)
    received_date = models.DateField()
    gross_settled = money()
    disallowed_amount = money(default=Decimal("0.00"))
    tds_withheld = money(default=Decimal("0.00"))
    net_received = money()
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-received_date", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "advice_number"], name="claims_remit_number_unique"),
            models.CheckConstraint(
                condition=Q(
                    gross_settled__gt=0,
                    disallowed_amount__gte=0,
                    tds_withheld__gte=0,
                    net_received__gte=0,
                    net_received=F("gross_settled") - F("disallowed_amount") - F("tds_withheld"),
                ),
                name="claims_remit_adds_up",
            ),
            models.CheckConstraint(condition=filled("reference_number"), name="claims_remit_has_reference"),
        ]


class RemittanceAllocation(AppendOnlyClaimsRecord):
    remittance = models.ForeignKey(RemittanceAdvice, on_delete=models.PROTECT, related_name="allocations")
    claim = models.ForeignKey(InsuranceClaim, on_delete=models.PROTECT, related_name="remittances")
    invoice = models.ForeignKey("billing.Invoice", on_delete=models.PROTECT, related_name="claim_remittances")
    settled_amount = money()
    disallowed_amount = money(default=Decimal("0.00"))
    tds_withheld = money(default=Decimal("0.00"))
    net_amount = money()
    billing_receipt = models.ForeignKey(
        "billing.Receipt", null=True, blank=True, on_delete=models.PROTECT, related_name="claim_allocations"
    )

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    settled_amount__gt=0,
                    disallowed_amount__gte=0,
                    tds_withheld__gte=0,
                    net_amount__gte=0,
                    net_amount=F("settled_amount") - F("disallowed_amount") - F("tds_withheld"),
                ),
                name="claims_alloc_adds_up",
            ),
        ]
