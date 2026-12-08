from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import AuditedModel, District, Facility, LocalLevel, Province

from .normalize import normalize_name


class PatientCategory(AuditedModel):
    """General, staff, senior citizen, VIP, government scheme ... Drives
    tariffs, discounts and privacy rules in later modules."""

    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=100)
    is_active = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "patient categories"
        ordering = ["name"]

    def __str__(self):
        return self.name


class Patient(AuditedModel):
    """Master patient index entry. The internal id is the primary key; the
    UHID is a unique business identifier. This keeps merge and unmerge safe."""

    class Sex(models.TextChoices):
        MALE = "M", "Male"
        FEMALE = "F", "Female"
        OTHER = "O", "Other"
        UNKNOWN = "U", "Unknown"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        UNKNOWN = "unknown", "Unknown patient (emergency)"
        MERGED = "merged", "Merged into another record"
        DECEASED = "deceased", "Deceased"

    uhid = models.CharField(max_length=20, unique=True, editable=False)
    registered_facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=200)
    name_local = models.CharField(max_length=200, blank=True)
    name_normalized = models.CharField(max_length=200, db_index=True, editable=False)
    sex = models.CharField(max_length=1, choices=Sex.choices)
    dob = models.DateField()
    dob_is_estimated = models.BooleanField(default=False)
    category = models.ForeignKey(PatientCategory, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    merged_into = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="merged_records")
    is_restricted = models.BooleanField(default=False, help_text="VIP, staff, HIV, psychiatry, MLC: visible to named roles only")

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["dob"])]
        constraints = [
            models.CheckConstraint(
                condition=(Q(status="merged", merged_into__isnull=False))
                | (~Q(status="merged") & Q(merged_into__isnull=True)),
                name="patient_merged_iff_merged_into",
            ),
        ]

    def save(self, *args, **kwargs):
        self.name_normalized = normalize_name(self.name)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "name" in update_fields:
            kwargs["update_fields"] = {*update_fields, "name_normalized"}
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.uhid} {self.name}"


class PatientIdentifier(AuditedModel):
    """Citizenship, national ID, passport, scheme numbers, legacy IDs.
    The number is stored encrypted; value_hash allows search and duplicate
    matching without decrypting."""

    class Kind(models.TextChoices):
        CITIZENSHIP = "citizenship", "Citizenship certificate"
        NATIONAL_ID = "national_id", "National ID"
        PASSPORT = "passport", "Passport"
        HIB = "hib", "Health Insurance Board number"
        SSF = "ssf", "Social Security Fund ID"
        CORPORATE = "corporate", "Corporate employee ID"
        LEGACY = "legacy", "Legacy hospital ID"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="identifiers")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    value_encrypted = models.TextField(editable=False)
    value_hash = models.CharField(max_length=64, db_index=True, editable=False)
    value_last4 = models.CharField(max_length=4, editable=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "value_hash"],
                condition=Q(is_active=True),
                name="uniq_active_identifier",
            ),
        ]

    def __str__(self):
        return f"{self.kind} ****{self.value_last4}"


class PatientContact(AuditedModel):
    class Kind(models.TextChoices):
        MOBILE = "mobile", "Mobile"
        LANDLINE = "landline", "Landline"
        EMAIL = "email", "E-mail"

    class BelongsTo(models.TextChoices):
        SELF = "self", "Patient"
        GUARDIAN = "guardian", "Guardian"
        FAMILY = "family", "Family member"
        OTHER = "other", "Other"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="contacts")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    value = models.CharField(max_length=120)
    belongs_to = models.CharField(max_length=10, choices=BelongsTo.choices, default=BelongsTo.SELF)
    is_primary = models.BooleanField(default=False)
    is_verified = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["kind", "value"])]
        constraints = [
            models.UniqueConstraint(
                fields=["patient", "kind"],
                condition=Q(is_primary=True),
                name="one_primary_contact_per_kind",
            ),
        ]

    def __str__(self):
        return f"{self.kind}: {self.value}"


class PatientAddress(AuditedModel):
    class Kind(models.TextChoices):
        PERMANENT = "permanent", "Permanent"
        TEMPORARY = "temporary", "Temporary"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="addresses")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.PERMANENT)
    province = models.ForeignKey(Province, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    district = models.ForeignKey(District, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    local_level = models.ForeignKey(LocalLevel, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    ward_no = models.PositiveSmallIntegerField(null=True, blank=True)
    street = models.CharField(max_length=200, blank=True)
    is_current = models.BooleanField(default=True)

    class Meta:
        verbose_name_plural = "patient addresses"


class PatientRelationship(AuditedModel):
    """Guardian, emergency contact or family link. related_patient links two
    registered patients so one phone can manage several family members."""

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="relationships")
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20, blank=True)
    relation = models.CharField(max_length=50)
    is_guardian = models.BooleanField(default=False)
    is_emergency_contact = models.BooleanField(default=False)
    related_patient = models.ForeignKey(Patient, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")


class Consent(AuditedModel):
    """Append-only record. Withdrawal sets withdrawn_at; rows are never deleted."""

    class Kind(models.TextChoices):
        TREATMENT_AND_DATA = "treatment_and_data", "Treatment and data processing"

    patient = models.ForeignKey(Patient, on_delete=models.CASCADE, related_name="consents")
    kind = models.CharField(max_length=30, choices=Kind.choices)
    text_version = models.CharField(max_length=20)
    granted_at = models.DateTimeField()
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    captured_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")


class PatientMerge(AuditedModel):
    """Audit and undo record for a merge. The snapshot holds what is needed
    to reverse it."""

    survivor = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="merges_as_survivor")
    merged_patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="merges_as_merged")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    reason = models.TextField()
    merged_at = models.DateTimeField()
    snapshot = models.JSONField(default=dict)
    unmerged_at = models.DateTimeField(null=True, blank=True)
    unmerged_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
