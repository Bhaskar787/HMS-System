from django.conf import settings
from django.db import models

from apps.core.models import AuditedModel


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
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.phone or self.email} → {self.patient_id}"