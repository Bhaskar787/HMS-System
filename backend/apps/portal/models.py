import uuid

from django.conf import settings
from django.db import models

from apps.core.models import AuditedModel
from apps.stores.models import TenantOwnedMixin


class PatientAccount(AuditedModel):
    """Links one online login to one patient record (one UHID).

    Staff log in through identity (StaffProfile + roles). Patients log in here instead,
    so a patient login can never open staff screens, and a patient only ever sees
    their own record.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="patient_account",
    )
    patient = models.OneToOneField(
        "patients.Patient", on_delete=models.PROTECT, related_name="portal_account",
    )
    # The patient can log in with either their phone or their email.
    # At least one is required; each can belong to only one account.
    phone = models.CharField(
        max_length=20, unique=True, null=True, blank=True,
        help_text="Login phone, normalised (e.g. 9800000001).",
    )
    email = models.EmailField(
        unique=True, null=True, blank=True,
        help_text="Login email, stored in lower case.",
    )
    is_verified = models.BooleanField(
        default=False, help_text="Phone confirmed (used when OTP is added).",
    )
    phone_verified_at = models.DateTimeField(null=True, blank=True, editable=False)
    contact_reverification_required = models.BooleanField(default=False, editable=False)
    consent_at = models.DateTimeField(
        help_text="When the patient agreed to the privacy notice (Privacy Act 2075).",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(phone__isnull=False) | models.Q(email__isnull=False),
                name="portal_account_has_phone_or_email",
                violation_error_message="A phone number or an email is required.",
            ),
        ]

    def save(self, *args, **kwargs):
        # One spelling per email, so "Sita@Mail.com" and "sita@mail.com" are the same login.
        if self.email:
            self.email = self.email.strip().lower()
        self.phone = self.phone or None          # empty text counts as "no phone"
        self.email = self.email or None
        fields = kwargs.get("update_fields")
        if self._state.adding or (fields is not None and "is_active" not in fields):
            return super().save(*args, **kwargs)
        from django.db import transaction
        from apps.identity.sessions import revoke_user_sessions
        with transaction.atomic():
            previous = type(self).objects.select_for_update().filter(pk=self.pk).values_list("is_active", flat=True).first()
            result = super().save(*args, **kwargs)
            if previous != self.is_active:
                revoke_user_sessions(self.user_id)
            return result

    def __str__(self):
        return f"Patient portal account {self.pk}"


class OTPChallenge(models.Model):
    class Purpose(models.TextChoices):
        REGISTER = "register"
        LINK = "link"
        LOGIN = "login"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    purpose = models.CharField(max_length=12, choices=Purpose.choices)
    contact_key = models.CharField(max_length=64, db_index=True)
    code_digest = models.CharField(max_length=64, editable=False)
    payload = models.TextField(editable=False, blank=True)
    created_at = models.DateTimeField()
    expires_at = models.DateTimeField(db_index=True)
    consumed_at = models.DateTimeField(null=True, blank=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    deliverable = models.BooleanField(default=False, editable=False)


class SyntheticPortalProvenance(models.Model):
    """Created only alongside a new local OTP registration; never backfilled."""
    account = models.OneToOneField(PatientAccount, on_delete=models.PROTECT, related_name="synthetic_provenance")
    phone_digest = models.CharField(max_length=64, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)


class OTPAbuseBucket(models.Model):
    key = models.CharField(primary_key=True, max_length=64)
    window_start = models.DateTimeField()
    count = models.PositiveIntegerField(default=0)
    last_request = models.DateTimeField(null=True, blank=True)


class AssistedVerification(models.Model):
    """In-person authorization. This never establishes mobile ownership."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT)
    facility = models.ForeignKey("core.Facility", on_delete=models.PROTECT)
    staff = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT)
    ticket_digest = models.CharField(max_length=64, unique=True, editable=False)
    contact_key = models.CharField(max_length=64, editable=False)
    reason = models.CharField(max_length=32)
    verified_in_person_at = models.DateTimeField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)


class TeleconsultSession(TenantOwnedMixin, AuditedModel):
    """Tele-consultation link and join window attached to a scheduled appointment."""

    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Scheduled"
        LIVE = "live", "Live"
        ENDED = "ended", "Ended"
        CANCELLED = "cancelled", "Cancelled"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appointment = models.OneToOneField(
        "scheduling.Appointment", on_delete=models.PROTECT, related_name="teleconsult_session"
    )
    teleconsult_url = models.URLField(max_length=500)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SCHEDULED)
    join_window_minutes_before = models.PositiveSmallIntegerField(default=15)
    join_window_minutes_after = models.PositiveSmallIntegerField(default=30)
    started_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(join_window_minutes_before__lte=180, join_window_minutes_after__lte=240),
                name="portal_teleconsult_window_range",
            ),
        ]


class RecordShareLink(TenantOwnedMixin, AuditedModel):
    """Time-limited, revocable read-only share link for a patient's summary or released reports."""

    class Scope(models.TextChoices):
        SUMMARY = "summary", "Visit summary"
        REPORTS = "reports", "Released lab reports"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey(
        "patients.Patient", on_delete=models.PROTECT, related_name="record_share_links"
    )
    account = models.ForeignKey(
        PatientAccount, on_delete=models.PROTECT, related_name="record_share_links"
    )
    token_hash = models.CharField(max_length=64, unique=True, editable=False)
    token_prefix = models.CharField(max_length=12, editable=False)
    scope = models.CharField(max_length=16, choices=Scope.choices)
    recipient_label = models.CharField(max_length=120, blank=True)
    expires_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)
    access_count = models.PositiveIntegerField(default=0)
    last_accessed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["facility", "patient", "-created_at"], name="portal_share_patient_idx"),
        ]
