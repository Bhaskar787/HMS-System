from contextvars import ContextVar
import uuid
from datetime import timedelta

from django.conf import settings
from django.contrib.postgres.functions import RandomUUID
from django.core.exceptions import ValidationError
from django.core.validators import EmailValidator
from django.db import models, transaction
from django.db.models import F, Q
from django.utils import timezone

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel, District, Facility, LocalLevel, Province
from apps.core.tenant_context import TenantScopedManagerMixin

from .normalize import normalize_contact, normalize_name
from .uhid import validate_uhid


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


# Django's bulk_update() calls update() internally; this lets that one call through.
_internal_name_write: ContextVar = ContextVar("patient_internal_name_write", default=False)


class PatientQuerySet(models.QuerySet):
    """bulk_create / update skip Patient.save(), which keeps name_normalized
    in step with name. Handle them here so legacy-data loads cannot leave it
    empty or stale."""

    def bulk_create(self, objs, *args, **kwargs):
        objs = list(objs)
        for obj in objs:
            obj.name_normalized = normalize_name(obj.name)
            if obj.registered_facility_id and obj.tenant_id is None:
                obj.tenant_id = obj.registered_facility.tenant_id
        created = super().bulk_create(objs, *args, **kwargs)
        for obj in created:
            obj._loaded_pk = obj.pk
        return created

    def bulk_update(self, objs, fields, *args, **kwargs):
        objs = list(objs)
        if "id" in fields or "pk" in fields:
            raise ValueError("A patient's UUID primary key is immutable.")
        if "name" in fields:
            for obj in objs:
                obj.name_normalized = normalize_name(obj.name)
            fields = [*fields, "name_normalized"]
        token = _internal_name_write.set(True)
        try:
            return super().bulk_update(objs, fields, *args, **kwargs)
        finally:
            _internal_name_write.reset(token)

    def update(self, **kwargs):
        if "id" in kwargs or "pk" in kwargs:
            raise ValueError("A patient's UUID primary key is immutable.")
        if ("name" in kwargs or "name_normalized" in kwargs) and not _internal_name_write.get():
            raise ValueError("Change a patient's name with save() so name_normalized stays in step.")
        if {"is_restricted", "status"}.intersection(kwargs):
            if PatientDepartmentAccessGrant.objects.filter(patient_id__in=self.values("pk"), closed_at__isnull=True).exists():
                raise ValueError("Use patient save to invalidate department access.")
        return super().update(**kwargs)


class TenantPatientManager(TenantScopedManagerMixin, models.Manager.from_queryset(PatientQuerySet)):
    pass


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

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, db_default=RandomUUID(), editable=False)

    uhid = models.CharField(max_length=20, unique=True, editable=False, validators=[validate_uhid])
    tenant = models.ForeignKey("core.Tenant", on_delete=models.PROTECT, related_name="patients")
    registered_facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")
    name = models.CharField(max_length=200)
    name_local = models.CharField(max_length=200, blank=True)
    name_normalized = models.CharField(max_length=200, db_index=True, editable=False)
    sex = models.CharField(max_length=1, choices=Sex.choices)
    dob = models.DateField(null=True, blank=True, help_text="Required, except for an unknown (emergency) patient.")
    dob_is_estimated = models.BooleanField(default=False)
    category = models.ForeignKey(PatientCategory, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    merged_into = models.ForeignKey("self", null=True, blank=True, on_delete=models.PROTECT, related_name="merged_records")
    is_restricted = models.BooleanField(default=False, help_text="VIP, staff, HIV, psychiatry, MLC: visible to named roles only")

    objects = TenantPatientManager()
    unscoped = PatientQuerySet.as_manager()

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._loaded_pk = instance.pk
        return instance

    def refresh_from_db(self, *args, **kwargs):
        super().refresh_from_db(*args, **kwargs)
        self._loaded_pk = self.pk

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["dob"])]
        constraints = [
            models.CheckConstraint(
                condition=(Q(status="merged", merged_into__isnull=False))
                | (~Q(status="merged") & Q(merged_into__isnull=True)),
                name="patient_merged_iff_merged_into",
            ),
            models.CheckConstraint(
                condition=~Q(merged_into=F("id")),
                name="patient_not_merged_into_self",
            ),
            models.CheckConstraint(
                condition=~Q(uhid=""),
                name="patient_uhid_not_blank",
            ),
            models.CheckConstraint(
                condition=~Q(name_normalized=""),
                name="patient_name_not_blank",
            ),
            models.CheckConstraint(
                condition=Q(dob__isnull=False) | Q(status="unknown"),
                name="patient_dob_required_unless_unknown",
            ),
        ]

    def _check_merge_target(self):
        """A record may only be merged into a surviving (non-merged) record,
        never itself. This also rules out chains and A->B->A loops. The merge
        service must lock both rows (lowest id first) so two simultaneous
        merges cannot slip past this check."""
        if self.merged_into_id is None:
            return
        if self.pk is not None and self.merged_into_id == self.pk:
            raise ValidationError({"merged_into": "A patient cannot be merged into itself."})
        target_status = (
            Patient.objects.filter(pk=self.merged_into_id).values_list("status", flat=True).first()
        )
        if target_status == self.Status.MERGED:
            raise ValidationError(
                {"merged_into": "The target record is itself merged. Merge into the surviving record."}
            )

    def clean(self):
        errors = {}
        if not normalize_name(self.name):
            errors["name"] = "Enter the patient's name."
        if self.dob is None and self.status != self.Status.UNKNOWN:
            errors["dob"] = "Date of birth is required (enter an estimate and tick 'estimated' if unsure)."
        if self.dob is not None and self.dob > timezone.localdate():
            errors["dob"] = "Date of birth cannot be in the future."
        if errors:
            raise ValidationError(errors)
        self._check_merge_target()

    @transaction.atomic
    def save(self, *args, **kwargs):
        loaded_pk = getattr(self, "_loaded_pk", None)
        if loaded_pk is not None and self.pk != loaded_pk:
            raise ValidationError({"id": "A patient's UUID primary key is immutable."})
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and {"id", "pk"}.intersection(update_fields):
            raise ValidationError({"id": "A patient's UUID primary key is immutable."})
        previous = None
        if not self._state.adding:
            previous = Patient.objects.select_for_update().filter(pk=self.pk).values("is_restricted", "status").first()
        self.name_normalized = normalize_name(self.name)
        if self.registered_facility_id and self.tenant_id is None:
            self.tenant_id = self.registered_facility.tenant_id
        if update_fields is not None and "name" in update_fields:
            kwargs["update_fields"] = {*update_fields, "name_normalized"}
        self._check_merge_target()
        super().save(*args, **kwargs)
        if previous:
            current = Patient.objects.filter(pk=self.pk).values("is_restricted", "status").get()
            if ((current["is_restricted"] and not previous["is_restricted"])
                    or (current["status"] == self.Status.MERGED and previous["status"] != self.Status.MERGED)):
                from .access_services import invalidate_access
                invalidate_access(request=None, facility=self.registered_facility, patient=self,
                                  reason="patient_restricted" if current["is_restricted"] else "patient_merged")
        self._loaded_pk = self.pk

    def __str__(self):
        return f"{self.uhid} {self.name}"


class PatientLegacyIdMap(models.Model):
    """Durable integer-to-UUID crosswalk used to verify and reverse the PK cutover.

    This is deliberately separate from Patient: the legacy integer is not kept
    as a Patient field. Rows are retained while UUID-era writes may need to be
    mapped back during a controlled rollback.
    """

    legacy_id = models.BigIntegerField(primary_key=True)
    patient = models.OneToOneField(Patient, on_delete=models.PROTECT, related_name="legacy_id_map")

    class Meta:
        db_table = "patients_patient_legacy_id_map"


class PatientIdentifier(AuditedModel):
    """Citizenship, national ID, passport, scheme numbers, legacy IDs.
    The number is stored encrypted; value_hash allows search and duplicate
    matching without decrypting. Create through services.add_identifier().

    issuer separates numbers that only mean something per issuing body (a
    corporate employee ID, a legacy hospital's ID, a passport's country)."""

    class Kind(models.TextChoices):
        CITIZENSHIP = "citizenship", "Citizenship certificate"
        NATIONAL_ID = "national_id", "National ID"
        PASSPORT = "passport", "Passport"
        HIB = "hib", "Health Insurance Board number"
        SSF = "ssf", "Social Security Fund ID"
        CORPORATE = "corporate", "Corporate employee ID"
        LEGACY = "legacy", "Legacy hospital ID"

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="identifiers")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    issuer = models.CharField(
        max_length=50, blank=True, default="",
        help_text="Employer, legacy system or issuing country. Blank for HIB, SSF and national documents.",
    )
    value_encrypted = models.TextField(editable=False)
    value_hash = models.CharField(max_length=64, db_index=True, editable=False)
    value_last4 = models.CharField(max_length=4, editable=False)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["kind", "issuer", "value_hash"],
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

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="contacts")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    value = models.CharField(max_length=120)
    value_normalized = models.CharField(max_length=120, editable=False, default="")
    belongs_to = models.CharField(max_length=10, choices=BelongsTo.choices, default=BelongsTo.SELF)
    is_primary = models.BooleanField(default=False)
    is_current = models.BooleanField(default=True)
    is_verified = models.BooleanField(default=False)

    class Meta:
        indexes = [models.Index(fields=["kind", "value_normalized"])]
        constraints = [
            models.UniqueConstraint(
                fields=["patient", "kind", "belongs_to"],
                condition=Q(is_primary=True),
                name="one_primary_contact_per_kind_and_owner",
            ),
            models.CheckConstraint(
                condition=~Q(value_normalized=""),
                name="contact_value_not_blank",
            ),
        ]

    def clean(self):
        normalized = normalize_contact(self.kind, self.value)
        if self.kind == self.Kind.EMAIL:
            EmailValidator()(self.value)
        elif not 7 <= len(normalized) <= 15:
            raise ValidationError({"value": "Enter a valid phone number (7 to 15 digits)."})

    def save(self, *args, **kwargs):
        self.value_normalized = normalize_contact(self.kind, self.value)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "value" in update_fields:
            kwargs["update_fields"] = {*update_fields, "value_normalized"}
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.kind}: {self.value}"


class PatientAddress(AuditedModel):
    class Kind(models.TextChoices):
        PERMANENT = "permanent", "Permanent"
        TEMPORARY = "temporary", "Temporary"

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="addresses")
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

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="relationships")
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20, blank=True)
    relation = models.CharField(max_length=50)
    is_guardian = models.BooleanField(default=False)
    is_emergency_contact = models.BooleanField(default=False)
    related_patient = models.ForeignKey(Patient, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(related_patient=F("patient")),
                name="relationship_not_self",
            ),
        ]


class ConsentQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("Use the consent withdrawal service to change consent.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("Consent records cannot be bulk updated.")

    def bulk_create(self, objs, *args, **kwargs):
        raise AppendOnlyError("Create consent records individually.")

    def delete(self):
        raise AppendOnlyError("Consent records are append-only and cannot be deleted.")


class Consent(AuditedModel):
    """Append-only record. Withdrawal sets withdrawn_at (use withdraw());
    rows are never deleted and their content never changes. To record a new
    consent after withdrawal, add a new row."""

    class Kind(models.TextChoices):
        TREATMENT_AND_DATA = "treatment_and_data", "Treatment and data processing"
        PORTAL_LINK = "portal_link", "Patient portal account linking"

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="consents")
    kind = models.CharField(max_length=30, choices=Kind.choices)
    text_version = models.CharField(max_length=20)
    granted_at = models.DateTimeField()
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    captured_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    objects = ConsentQuerySet.as_manager()

    _IMMUTABLE = ("patient_id", "kind", "text_version", "granted_at", "captured_by_id")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["patient", "kind"],
                condition=Q(withdrawn_at__isnull=True),
                name="one_active_consent_per_kind",
            ),
            models.CheckConstraint(
                condition=Q(withdrawn_at__isnull=True) | Q(withdrawn_at__gte=F("granted_at")),
                name="consent_withdrawn_after_granted",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            original = Consent.objects.filter(pk=self.pk).values(*self._IMMUTABLE, "withdrawn_at").first()
            if original is not None and any(original[f] != getattr(self, f) for f in self._IMMUTABLE):
                raise AppendOnlyError("Consent records are append-only; only withdrawn_at may change.")
            if original and original["withdrawn_at"] and self.withdrawn_at != original["withdrawn_at"]:
                raise AppendOnlyError("A withdrawn consent cannot be restored in place.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Consent records are append-only and cannot be deleted.")

    def withdraw(self, when=None):
        self.withdrawn_at = when or timezone.now()
        self.save(update_fields=["withdrawn_at"])


class MergeRecordQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("Merge history is immutable.")

    def delete(self):
        raise AppendOnlyError("Merge history is immutable.")

    def bulk_update(self, *args, **kwargs):
        raise AppendOnlyError("Merge history is immutable.")

    def bulk_create(self, *args, **kwargs):
        raise AppendOnlyError("Create merge history individually.")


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
    request = models.OneToOneField("PatientMergeRequest", null=True, blank=True, on_delete=models.PROTECT, related_name="execution")
    objects = MergeRecordQuerySet.as_manager()

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Merge history is immutable.")
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Merge history is immutable.")

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=~Q(survivor=F("merged_patient")),
                name="merge_survivor_differs_from_merged",
            ),
            # Segregation of duties (report 7.2): the approver is not the requester.
            models.CheckConstraint(
                condition=~Q(requested_by=F("approved_by")),
                name="merge_approver_differs_from_requester",
            ),
            models.CheckConstraint(
                condition=Q(unmerged_at__isnull=True) | Q(unmerged_at__gte=F("merged_at")),
                name="merge_unmerged_after_merged",
            ),
            models.UniqueConstraint(
                fields=["merged_patient"],
                condition=Q(unmerged_at__isnull=True),
                name="one_active_merge_per_patient",
            ),
        ]


class PatientMergeRequest(models.Model):
    """Immutable, expiring request. Execution is recorded separately in PatientMerge."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    source = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="merge_requests_as_source")
    canonical = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="merge_requests_as_canonical")
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT)
    reason_encrypted = models.TextField(editable=False)
    state_digest = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    objects = MergeRecordQuerySet.as_manager()

    class Meta:
        constraints = [models.CheckConstraint(condition=~Q(source=F("canonical")), name="merge_request_distinct_patients")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Merge requests are immutable.")
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Merge requests are immutable.")


class CorrectionHistoryQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("Correction history is immutable.")

    def delete(self):
        raise AppendOnlyError("Correction history is immutable.")

    def bulk_update(self, *args, **kwargs):
        raise AppendOnlyError("Correction history is immutable.")

    def bulk_create(self, *args, **kwargs):
        raise AppendOnlyError("Create correction history individually.")


class PatientCorrectionHistory(models.Model):
    """Append-only, encrypted correction evidence. Never display ciphertext in Admin."""

    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="correction_history")
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT)
    department = models.ForeignKey("core.Department", null=True, on_delete=models.PROTECT)
    version = models.PositiveIntegerField()
    fields = models.JSONField(default=list)
    evidence_encrypted = models.TextField(editable=False)
    outcome = models.CharField(max_length=16, default="applied")
    created_at = models.DateTimeField(auto_now_add=True)
    objects = CorrectionHistoryQuerySet.as_manager()

    class Meta:
        ordering = ["-version"]
        constraints = [models.UniqueConstraint(fields=["patient", "version"], name="unique_patient_correction_version")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Correction history is immutable.")
        kwargs["force_insert"] = True
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Correction history is immutable.")


class DepartmentAccessHistoryQuerySet(models.QuerySet):
    def delete(self):
        raise AppendOnlyError("Access history cannot be deleted.")

    def update(self, **kwargs):
        raise AppendOnlyError("Use the access lifecycle service.")

    def bulk_update(self, *args, **kwargs):
        raise AppendOnlyError("Access history cannot be bulk updated.")

    def bulk_create(self, *args, **kwargs):
        raise AppendOnlyError("Access history cannot be bulk created.")


class DepartmentAccessHistory(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(Patient, on_delete=models.PROTECT, related_name="+")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    objects = DepartmentAccessHistoryQuerySet.as_manager()

    class Meta:
        abstract = True

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Access history cannot be deleted.")


class PatientDepartmentAccessRequest(DepartmentAccessHistory):
    class Status(models.TextChoices):
        PENDING = "pending"
        APPROVED = "approved"
        REJECTED = "rejected"
        EXPIRED = "expired"

    class Purpose(models.TextChoices):
        CARE_COORDINATION = "care_coordination"
        REGISTRATION_REFERRAL = "registration_referral"
        CONTINUING_CARE = "continuing_care"

    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    purpose = models.CharField(max_length=40, choices=Purpose.choices)
    requested_expires_at = models.DateTimeField()
    created_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    decided_at = models.DateTimeField(null=True)
    decision_reason = models.CharField(max_length=40, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(expires_at__gt=F("created_at")), name="pda_request_expiry"),
            models.CheckConstraint(condition=(
                Q(status="pending", decided_by__isnull=True, decided_at__isnull=True, decision_reason="")
                | Q(status__in=["approved", "rejected", "expired"], decided_at__isnull=False)
            ), name="pda_request_decision"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            old = type(self).objects.get(pk=self.pk)
            fixed = ("patient_id", "facility_id", "department_id", "requester_id", "purpose",
                     "requested_expires_at", "created_at", "expires_at")
            if old.status != self.Status.PENDING or any(getattr(old, f) != getattr(self, f) for f in fixed):
                raise AppendOnlyError("Access request history is immutable.")
            if self.status not in (self.Status.APPROVED, self.Status.REJECTED, self.Status.EXPIRED):
                raise AppendOnlyError("Invalid access request transition.")
        super().save(*args, **kwargs)


class PatientDepartmentAccessGrant(DepartmentAccessHistory):
    class Closure(models.TextChoices):
        EXPIRED = "expired"
        REVOKED = "revoked"
        INVALIDATED = "invalidated"
        SUPERSEDED = "superseded"

    request = models.OneToOneField(PatientDepartmentAccessRequest, on_delete=models.PROTECT, related_name="grant")
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    issued_at = models.DateTimeField(default=timezone.now, editable=False)
    expires_at = models.DateTimeField()
    purpose = models.CharField(max_length=40, choices=PatientDepartmentAccessRequest.Purpose.choices)
    closed_at = models.DateTimeField(null=True)
    closure = models.CharField(max_length=12, choices=Closure.choices, blank=True)
    closed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.PROTECT, related_name="+")
    closure_reason = models.CharField(max_length=40, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["patient", "department"], condition=Q(closed_at__isnull=True),
                                    name="pda_one_open_grant"),
            models.CheckConstraint(condition=Q(expires_at__gt=F("issued_at")), name="pda_grant_expiry"),
            models.CheckConstraint(condition=Q(expires_at__lte=F("issued_at") + timedelta(days=30)),
                                   name="pda_grant_max_duration"),
            models.CheckConstraint(condition=(
                Q(closed_at__isnull=True, closure="", closed_by__isnull=True, closure_reason="")
                | Q(closed_at__isnull=False, closure="expired", closed_by__isnull=True, closure_reason="")
                | Q(closed_at__isnull=False, closure="revoked", closed_by__isnull=False)
                | Q(closed_at__isnull=False, closure="invalidated")
                | Q(closed_at__isnull=False, closure="superseded", closed_by__isnull=False)
            ), name="pda_grant_closure"),
        ]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            old = type(self).objects.get(pk=self.pk)
            fixed = ("patient_id", "facility_id", "department_id", "request_id", "issued_by_id",
                     "issued_at", "expires_at", "purpose")
            if old.closed_at or not self.closed_at or any(getattr(old, f) != getattr(self, f) for f in fixed):
                raise AppendOnlyError("Access grant history is immutable.")
        super().save(*args, **kwargs)
