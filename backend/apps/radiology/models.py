import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel
from apps.core.tenant_context import TenantScopedManagerMixin
from apps.stores.models import TenantOwnedMixin


class RadiologyRecord(TenantOwnedMixin, AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class AppendOnlyQuerySet(models.QuerySet):
    def _refuse(self, *args, **kwargs):
        raise AppendOnlyError("This radiology record is append-only.")

    update = delete = bulk_create = bulk_update = _refuse


class AppendOnlyManager(TenantScopedManagerMixin, models.Manager.from_queryset(AppendOnlyQuerySet)):
    pass


class RadiologyAppendOnlyRecord(RadiologyRecord):
    objects = AppendOnlyManager()
    unscoped = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("This radiology record is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("This radiology record is append-only.")


class Modality(RadiologyRecord):
    class Type(models.TextChoices):
        XRAY = "CR", "X-Ray (CR/DX)"
        DX = "DX", "Digital Radiography"
        USG = "US", "Ultrasound"
        CT = "CT", "Computed Tomography"
        MRI = "MR", "Magnetic Resonance Imaging"
        MAMMO = "MG", "Mammography"
        ECHO = "EC", "Echocardiography"
        OTHER = "OT", "Other"

    code = models.CharField(max_length=24)
    name = models.CharField(max_length=160)
    modality_type = models.CharField(max_length=8, choices=Type.choices, default=Type.XRAY)
    ae_title = models.CharField(max_length=32, blank=True)
    room = models.CharField(max_length=64, blank=True)
    department = models.ForeignKey("core.Department", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="rad_modality_code_unique"),
            models.CheckConstraint(condition=~Q(code="") & ~Q(name=""), name="rad_modality_named"),
        ]

    def __str__(self):
        return f"{self.code} ({self.modality_type})"


class ReportTemplate(RadiologyRecord):
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=160)
    modality_type = models.CharField(max_length=8, choices=Modality.Type.choices, blank=True)
    sections = models.JSONField(default=list)
    body_template = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="rad_template_code_unique"),
            models.CheckConstraint(condition=~Q(code="") & ~Q(name=""), name="rad_template_named"),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"


class ImagingProcedure(RadiologyRecord):
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=200)
    modality = models.ForeignKey(Modality, on_delete=models.PROTECT, related_name="procedures")
    requires_contrast = models.BooleanField(default=False)
    prep_notes = models.TextField(blank=True)
    default_template = models.ForeignKey(
        ReportTemplate, null=True, blank=True, on_delete=models.PROTECT, related_name="procedures"
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="rad_procedure_code_unique"),
            models.CheckConstraint(condition=~Q(code="") & ~Q(name=""), name="rad_procedure_named"),
        ]

    def __str__(self):
        return f"{self.code} - {self.name}"


class PacsConfig(RadiologyRecord):
    """Facility-level external PACS viewer integration settings (no hardcoded URLs)."""

    viewer_url_template = models.CharField(max_length=500, blank=True)
    ae_title = models.CharField(max_length=32, blank=True)
    dicomweb_base_url = models.CharField(max_length=500, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility"], name="rad_pacs_one_config_per_facility"),
        ]


class ImagingOrder(RadiologyRecord):
    class Priority(models.TextChoices):
        ROUTINE = "routine", "Routine"
        URGENT = "urgent", "Urgent"
        STAT = "stat", "STAT"

    class Status(models.TextChoices):
        ORDERED = "ordered", "Ordered"
        SCHEDULED = "scheduled", "Scheduled"
        IN_PROGRESS = "in_progress", "In progress"
        COMPLETED = "completed", "Completed"
        REPORTED = "reported", "Reported"
        AUTHORISED = "authorised", "Authorised"
        CANCELLED = "cancelled", "Cancelled"

    class PregnancyStatus(models.TextChoices):
        UNKNOWN = "unknown", "Unknown"
        NOT_PREGNANT = "not_pregnant", "Not pregnant"
        PREGNANT = "pregnant", "Pregnant"
        NOT_APPLICABLE = "not_applicable", "Not applicable"

    class ContrastScreen(models.TextChoices):
        NOT_REQUIRED = "not_required", "Contrast not required"
        CLEARED = "cleared", "Cleared"
        ALLERGY_FLAGGED = "allergy_flagged", "Allergy / renal flag"

    OPEN_STATUSES = (
        Status.ORDERED,
        Status.SCHEDULED,
        Status.IN_PROGRESS,
        Status.COMPLETED,
        Status.REPORTED,
    )
    CLOSED_STATUSES = (Status.AUTHORISED, Status.CANCELLED)

    accession_number = models.CharField(max_length=40, editable=False)
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="imaging_orders")
    encounter = models.ForeignKey(
        "emr.Encounter", null=True, blank=True, on_delete=models.PROTECT, related_name="imaging_orders"
    )
    admission = models.ForeignKey(
        "ipd.Admission", null=True, blank=True, on_delete=models.PROTECT, related_name="imaging_orders"
    )
    department = models.ForeignKey(
        "core.Department", null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    ordering_practitioner = models.ForeignKey(
        "identity.PractitionerProfile", null=True, blank=True, on_delete=models.PROTECT, related_name="imaging_orders"
    )
    procedure = models.ForeignKey(ImagingProcedure, on_delete=models.PROTECT, related_name="orders")
    modality = models.ForeignKey(Modality, on_delete=models.PROTECT, related_name="orders")
    priority = models.CharField(max_length=12, choices=Priority.choices, default=Priority.ROUTINE)
    clinical_indication = models.TextField()
    pregnancy_status = models.CharField(
        max_length=16, choices=PregnancyStatus.choices, default=PregnancyStatus.UNKNOWN
    )
    contrast_allergy_screen = models.CharField(
        max_length=20, choices=ContrastScreen.choices, default=ContrastScreen.NOT_REQUIRED
    )
    contrast_notes = models.TextField(blank=True)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ORDERED)
    scheduled_at = models.DateTimeField(null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancelled_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    cancel_reason = models.CharField(max_length=300, blank=True)
    revision = models.PositiveIntegerField(default=1)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "accession_number"], name="rad_accession_unique"),
            models.CheckConstraint(
                condition=~Q(status="cancelled") | ~Q(cancel_reason=""),
                name="rad_cancelled_has_reason",
            ),
        ]

    def __str__(self):
        return f"{self.accession_number} ({self.procedure.code})"


class DoseLog(RadiologyAppendOnlyRecord):
    order = models.ForeignKey(ImagingOrder, on_delete=models.PROTECT, related_name="dose_logs")
    modality = models.ForeignKey(Modality, on_delete=models.PROTECT, related_name="+")
    kvp = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    mas = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    ctdi_vol = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    dlp = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    dap = models.DecimalField(max_digits=10, decimal_places=3, null=True, blank=True)
    notes = models.CharField(max_length=300, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    recorded_at = models.DateTimeField()

    class Meta:
        ordering = ["-recorded_at"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    (Q(kvp__isnull=True) | Q(kvp__gte=0))
                    & (Q(mas__isnull=True) | Q(mas__gte=0))
                    & (Q(ctdi_vol__isnull=True) | Q(ctdi_vol__gte=0))
                    & (Q(dlp__isnull=True) | Q(dlp__gte=0))
                    & (Q(dap__isnull=True) | Q(dap__gte=0))
                ),
                name="rad_dose_nonnegative",
            ),
        ]


class ImagingReport(RadiologyRecord):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        AUTHORISED = "authorised", "Authorised"

    order = models.OneToOneField(ImagingOrder, on_delete=models.PROTECT, related_name="report")
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.DRAFT)
    current_version = models.PositiveIntegerField(default=1)
    drafted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    authorised_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    authorised_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(status="draft", authorised_at__isnull=True, authorised_by__isnull=True)
                    | Q(status="authorised", authorised_at__isnull=False, authorised_by__isnull=False)
                ),
                name="rad_report_authorisation_metadata",
            ),
        ]


class ImagingReportVersion(RadiologyAppendOnlyRecord):
    report = models.ForeignKey(ImagingReport, on_delete=models.PROTECT, related_name="versions")
    version_number = models.PositiveIntegerField()
    template = models.ForeignKey(ReportTemplate, null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    findings = models.TextField()
    impression = models.TextField()
    structured_data = models.JSONField(default=dict)
    is_critical_finding = models.BooleanField(default=False)
    critical_communicated_to = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-version_number"]
        constraints = [
            models.UniqueConstraint(fields=["report", "version_number"], name="rad_report_version_unique"),
        ]


class ImagingAddendum(RadiologyAppendOnlyRecord):
    report = models.ForeignKey(ImagingReport, on_delete=models.PROTECT, related_name="addenda")
    addendum_number = models.PositiveIntegerField()
    reason = models.CharField(max_length=300)
    text = models.TextField()
    signed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    signed_at = models.DateTimeField()

    class Meta:
        ordering = ["addendum_number"]
        constraints = [
            models.UniqueConstraint(fields=["report", "addendum_number"], name="rad_report_addendum_unique"),
            models.CheckConstraint(condition=~Q(reason="") & ~Q(text=""), name="rad_addendum_nonempty"),
        ]


class PacsStudyLink(RadiologyRecord):
    order = models.ForeignKey(ImagingOrder, on_delete=models.PROTECT, related_name="pacs_links")
    study_instance_uid = models.CharField(max_length=128)
    series_count = models.PositiveIntegerField(default=0)
    instance_count = models.PositiveIntegerField(default=0)
    notes = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "order", "study_instance_uid"], name="rad_pacs_study_uid_unique"
            ),
            models.CheckConstraint(condition=~Q(study_instance_uid=""), name="rad_pacs_uid_nonempty"),
        ]
