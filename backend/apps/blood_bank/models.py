import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel
from apps.core.tenant_context import TenantScopedManagerMixin
from apps.stores.models import TenantOwnedMixin


class BloodBankRecord(TenantOwnedMixin, AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class AppendOnlyQuerySet(models.QuerySet):
    def _refuse(self, *args, **kwargs):
        raise AppendOnlyError("This blood bank record is append-only.")

    update = delete = bulk_create = bulk_update = _refuse


class AppendOnlyManager(TenantScopedManagerMixin, models.Manager.from_queryset(AppendOnlyQuerySet)):
    pass


class BloodBankAppendOnlyRecord(BloodBankRecord):
    objects = AppendOnlyManager()
    unscoped = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("This blood bank record is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("This blood bank record is append-only.")


class AboGroup(models.TextChoices):
    A = "A", "A"
    B = "B", "B"
    AB = "AB", "AB"
    O = "O", "O"


class RhFactor(models.TextChoices):
    POS = "pos", "Rh+"
    NEG = "neg", "Rh-"


class ComponentType(models.TextChoices):
    WHOLE_BLOOD = "whole_blood", "Whole blood"
    PRBC = "prbc", "Packed RBC (PRBC)"
    FFP = "ffp", "Fresh Frozen Plasma (FFP)"
    PLATELETS = "platelets", "Platelet concentrate"
    CRYO = "cryo", "Cryoprecipitate"


class BloodBankSettings(BloodBankRecord):
    """Facility-configured eligibility and crossmatch validity thresholds."""

    min_haemoglobin_g_dl = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    min_weight_kg = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    min_donation_interval_days = models.PositiveSmallIntegerField(null=True, blank=True)
    crossmatch_validity_hours = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility"], name="bb_one_settings_per_facility"),
        ]


class BloodDonor(BloodBankRecord):
    class DeferralStatus(models.TextChoices):
        ELIGIBLE = "eligible", "Eligible"
        TEMPORARY = "temporary", "Temporarily deferred"
        PERMANENT = "permanent", "Permanently deferred"

    donor_code = models.CharField(max_length=32, editable=False)
    full_name = models.CharField(max_length=200)
    phone = models.CharField(max_length=30)
    abo_group = models.CharField(max_length=3, choices=AboGroup.choices)
    rh_factor = models.CharField(max_length=3, choices=RhFactor.choices)
    date_of_birth = models.DateField(null=True, blank=True)
    age_years = models.PositiveSmallIntegerField(null=True, blank=True)
    deferral_status = models.CharField(
        max_length=12, choices=DeferralStatus.choices, default=DeferralStatus.ELIGIBLE
    )
    deferred_until = models.DateField(null=True, blank=True)
    deferral_reason = models.CharField(max_length=300, blank=True)
    last_donation_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["full_name", "donor_code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "donor_code"], name="bb_donor_code_unique"),
            models.CheckConstraint(condition=~Q(full_name="") & ~Q(phone=""), name="bb_donor_named"),
        ]

    def __str__(self):
        return f"{self.donor_code} {self.full_name} ({self.abo_group}{'+' if self.rh_factor == 'pos' else '-'})"


class DonorScreening(BloodBankAppendOnlyRecord):
    donor = models.ForeignKey(BloodDonor, on_delete=models.PROTECT, related_name="screenings")
    screened_at = models.DateTimeField()
    haemoglobin_g_dl = models.DecimalField(max_digits=5, decimal_places=2)
    bp_systolic = models.PositiveSmallIntegerField()
    bp_diastolic = models.PositiveSmallIntegerField()
    weight_kg = models.DecimalField(max_digits=5, decimal_places=2)
    questionnaire_passed = models.BooleanField()
    passed = models.BooleanField()
    deferred_reason = models.CharField(max_length=300, blank=True)
    defer_until = models.DateField(null=True, blank=True)
    screened_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-screened_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(haemoglobin_g_dl__gt=0) & Q(weight_kg__gt=0) & Q(bp_systolic__gt=0) & Q(bp_diastolic__gt=0),
                name="bb_screening_vitals_positive",
            ),
            models.CheckConstraint(
                condition=Q(passed=True) | ~Q(deferred_reason=""),
                name="bb_failed_screening_has_reason",
            ),
        ]


class BloodDonation(BloodBankRecord):
    class MarkerResult(models.TextChoices):
        PENDING = "pending", "Pending"
        NEGATIVE = "negative", "Negative"
        REACTIVE = "reactive", "Reactive"

    class TtiStatus(models.TextChoices):
        PENDING = "pending", "Pending"
        CLEARED = "cleared", "Cleared"
        REACTIVE = "reactive", "Reactive (Quarantined)"

    unit_number = models.CharField(max_length=40, editable=False)
    donor = models.ForeignKey(BloodDonor, on_delete=models.PROTECT, related_name="donations")
    screening = models.ForeignKey(DonorScreening, on_delete=models.PROTECT, related_name="donations")
    collection_date = models.DateTimeField()
    volume_ml = models.PositiveSmallIntegerField()
    abo_group = models.CharField(max_length=3, choices=AboGroup.choices)
    rh_factor = models.CharField(max_length=3, choices=RhFactor.choices)
    collected_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    hiv_status = models.CharField(max_length=10, choices=MarkerResult.choices, default=MarkerResult.PENDING)
    hbv_status = models.CharField(max_length=10, choices=MarkerResult.choices, default=MarkerResult.PENDING)
    hcv_status = models.CharField(max_length=10, choices=MarkerResult.choices, default=MarkerResult.PENDING)
    syphilis_status = models.CharField(max_length=10, choices=MarkerResult.choices, default=MarkerResult.PENDING)
    malaria_status = models.CharField(max_length=10, choices=MarkerResult.choices, default=MarkerResult.PENDING)
    tti_status = models.CharField(max_length=10, choices=TtiStatus.choices, default=TtiStatus.PENDING)
    tti_screened_at = models.DateTimeField(null=True, blank=True)
    tti_screened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["-collection_date"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "unit_number"], name="bb_unit_number_unique"),
            models.CheckConstraint(condition=Q(volume_ml__gt=0), name="bb_donation_volume_positive"),
        ]


class BloodComponent(BloodBankRecord):
    class Status(models.TextChoices):
        QUARANTINED = "quarantined", "Quarantined"
        AVAILABLE = "available", "Available"
        RESERVED = "reserved", "Reserved"
        ISSUED = "issued", "Issued"
        TRANSFUSED = "transfused", "Transfused"
        DISCARDED = "discarded", "Discarded"

    donation = models.ForeignKey(BloodDonation, on_delete=models.PROTECT, related_name="components")
    component_code = models.CharField(max_length=60)
    component_type = models.CharField(max_length=16, choices=ComponentType.choices)
    abo_group = models.CharField(max_length=3, choices=AboGroup.choices)
    rh_factor = models.CharField(max_length=3, choices=RhFactor.choices)
    volume_ml = models.PositiveSmallIntegerField()
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.QUARANTINED)
    discard_reason = models.CharField(max_length=300, blank=True)
    discarded_at = models.DateTimeField(null=True, blank=True)
    discarded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        ordering = ["expires_at", "component_code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "component_code"], name="bb_component_code_unique"),
            models.CheckConstraint(condition=Q(volume_ml__gt=0), name="bb_component_volume_positive"),
            models.CheckConstraint(
                condition=~Q(status="discarded") | ~Q(discard_reason=""),
                name="bb_discarded_has_reason",
            ),
        ]


class BloodRequest(BloodBankRecord):
    class Urgency(models.TextChoices):
        ROUTINE = "routine", "Routine"
        URGENT = "urgent", "Urgent"
        EMERGENCY = "emergency", "Emergency"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        CROSSMATCHED = "crossmatched", "Crossmatched"
        PARTIALLY_ISSUED = "partially_issued", "Partially issued"
        ISSUED = "issued", "Issued"
        CANCELLED = "cancelled", "Cancelled"

    OPEN_STATUSES = (Status.PENDING, Status.CROSSMATCHED, Status.PARTIALLY_ISSUED)

    request_number = models.CharField(max_length=40, editable=False)
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="blood_requests")
    encounter = models.ForeignKey(
        "emr.Encounter", null=True, blank=True, on_delete=models.PROTECT, related_name="blood_requests"
    )
    admission = models.ForeignKey(
        "ipd.Admission", null=True, blank=True, on_delete=models.PROTECT, related_name="blood_requests"
    )
    department = models.ForeignKey("core.Department", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    component_type = models.CharField(max_length=16, choices=ComponentType.choices)
    units_requested = models.PositiveSmallIntegerField()
    units_issued = models.PositiveSmallIntegerField(default=0)
    urgency = models.CharField(max_length=12, choices=Urgency.choices, default=Urgency.ROUTINE)
    patient_abo = models.CharField(max_length=3, choices=AboGroup.choices)
    patient_rh = models.CharField(max_length=3, choices=RhFactor.choices)
    indication = models.TextField(blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    cancel_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "request_number"], name="bb_request_number_unique"),
            models.CheckConstraint(
                condition=Q(units_requested__gt=0) & Q(units_issued__lte=models.F("units_requested")),
                name="bb_request_units_valid",
            ),
        ]


class CrossMatch(BloodBankRecord):
    class Compatibility(models.TextChoices):
        COMPATIBLE = "compatible", "Compatible"
        INCOMPATIBLE = "incompatible", "Incompatible"

    blood_request = models.ForeignKey(BloodRequest, on_delete=models.PROTECT, related_name="crossmatches")
    component = models.ForeignKey(BloodComponent, on_delete=models.PROTECT, related_name="crossmatches")
    major_compatible = models.BooleanField()
    minor_compatible = models.BooleanField()
    compatibility_result = models.CharField(max_length=14, choices=Compatibility.choices)
    tested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    tested_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-tested_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["component"],
                condition=Q(is_active=True),
                name="bb_one_active_crossmatch_per_component",
            ),
        ]


class BloodIssue(BloodBankRecord):
    issue_number = models.CharField(max_length=40, editable=False)
    blood_request = models.ForeignKey(BloodRequest, on_delete=models.PROTECT, related_name="issues")
    component = models.OneToOneField(BloodComponent, on_delete=models.PROTECT, related_name="issue")
    crossmatch = models.ForeignKey(CrossMatch, on_delete=models.PROTECT, related_name="issues")
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    issued_to = models.CharField(max_length=200)
    issued_at = models.DateTimeField()

    class Meta:
        ordering = ["-issued_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "issue_number"], name="bb_issue_number_unique"),
        ]


class TransfusionRecord(BloodBankRecord):
    class Status(models.TextChoices):
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        STOPPED_REACTION = "stopped_reaction", "Stopped due to reaction"

    issue = models.OneToOneField(BloodIssue, on_delete=models.PROTECT, related_name="transfusion")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)
    pre_vitals = models.JSONField(default=dict)
    during_vitals = models.JSONField(default=dict)
    post_vitals = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.IN_PROGRESS)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-started_at"]


class TransfusionReaction(BloodBankAppendOnlyRecord):
    class Severity(models.TextChoices):
        MILD = "mild", "Mild"
        MODERATE = "moderate", "Moderate"
        SEVERE = "severe", "Severe"
        LIFE_THREATENING = "life_threatening", "Life-threatening"

    transfusion = models.ForeignKey(TransfusionRecord, on_delete=models.PROTECT, related_name="reactions")
    severity = models.CharField(max_length=20, choices=Severity.choices)
    reaction_type = models.CharField(max_length=120)
    symptoms = models.TextField()
    action_taken = models.TextField()
    occurred_at = models.DateTimeField()
    reported_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-occurred_at"]
        constraints = [
            models.CheckConstraint(
                condition=~Q(reaction_type="") & ~Q(symptoms="") & ~Q(action_taken=""),
                name="bb_reaction_documented",
            ),
        ]
