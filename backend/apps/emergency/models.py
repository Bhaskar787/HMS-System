"""Emergency department records.

An EmergencyVisit adds what only the ER needs (triage, bed, disposition, medico-legal case)
to an emr.Encounter of type ER. The encounter carries the visit number, the treating
doctor and the clinical record (vitals, note, diagnoses, prescriptions).
"""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel
from apps.core.tenant_context import TenantScopedManagerMixin
from apps.stores.models import TenantOwnedMixin

LEVELS = (1, 2, 3, 4, 5)


class EmergencyRecord(TenantOwnedMixin, AuditedModel):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class AppendOnlyQuerySet(models.QuerySet):
    def _refuse(self, *args, **kwargs):
        raise AppendOnlyError("This history is append-only.")

    update = delete = bulk_create = bulk_update = _refuse


class AppendOnlyManager(TenantScopedManagerMixin, models.Manager.from_queryset(AppendOnlyQuerySet)):
    pass


class AppendOnlyRecord(EmergencyRecord):
    objects = AppendOnlyManager()
    unscoped = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("This history is append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("This history is append-only.")


class EmergencySettings(EmergencyRecord):
    """One row per facility. Target minutes have no default: until the hospital sets its own,
    the board shows waiting times without judging them."""

    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    target_minutes_1 = models.PositiveSmallIntegerField(null=True, blank=True)
    target_minutes_2 = models.PositiveSmallIntegerField(null=True, blank=True)
    target_minutes_3 = models.PositiveSmallIntegerField(null=True, blank=True)
    target_minutes_4 = models.PositiveSmallIntegerField(null=True, blank=True)
    target_minutes_5 = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["facility"], name="emergency_one_settings_row")]


class EmergencyBed(EmergencyRecord):
    """A bed or trolley in the ER. The hospital-wide bed board belongs to IPD."""

    code = models.CharField(max_length=20)
    name = models.CharField(max_length=100, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="emergency_bed_code_unique"),
            models.CheckConstraint(condition=~Q(code=""), name="emergency_bed_has_code"),
        ]

    def __str__(self):
        return self.code


class EmergencyVisit(EmergencyRecord):
    class Status(models.TextChoices):
        OPEN = "open", "In the emergency department"
        CLOSED = "closed", "Closed"
        CANCELLED = "cancelled", "Registered by mistake"

    class ArrivalMode(models.TextChoices):
        WALK_IN = "walk_in", "Walked in"
        AMBULANCE = "ambulance", "Ambulance"
        POLICE = "police", "Brought by police"
        REFERRED = "referred", "Referred from another facility"
        OTHER = "other", "Other"

    encounter = models.OneToOneField("emr.Encounter", on_delete=models.PROTECT, related_name="emergency_visit")
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="emergency_visits")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    arrival_mode = models.CharField(max_length=12, choices=ArrivalMode.choices, default=ArrivalMode.WALK_IN)
    complaint = models.CharField(max_length=300, help_text="Why the patient came, in a few words.")
    brought_by = models.CharField(max_length=200, blank=True)
    identifying_marks = models.CharField(
        max_length=500, blank=True, help_text="Clothing, marks or belongings that may identify an unknown patient.")
    arrived_at = models.DateTimeField()
    closed_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=200, blank=True)
    # The newest TriageAssessment's level, kept here so the board can sort by it.
    current_level = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["-arrived_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["patient"], condition=Q(status="open"), name="emergency_one_open_visit_per_patient"),
            models.CheckConstraint(
                condition=Q(status="open", closed_at__isnull=True) | (~Q(status="open") & Q(closed_at__isnull=False)),
                name="emergency_visit_closed_has_time"),
            models.CheckConstraint(
                condition=(Q(status="cancelled") & ~Q(cancel_reason="")) | (~Q(status="cancelled") & Q(cancel_reason="")),
                name="emergency_visit_cancel_has_reason"),
            models.CheckConstraint(
                condition=Q(current_level__isnull=True) | Q(current_level__in=LEVELS), name="emergency_visit_level_range"),
        ]
        indexes = [models.Index(fields=["facility", "status", "-arrived_at"], name="emergency_board_idx")]


class TriageAssessment(AppendOnlyRecord):
    """A triage level as decided by a nurse or doctor. Re-triage adds a row."""

    visit = models.ForeignKey(EmergencyVisit, on_delete=models.PROTECT, related_name="triage_history")
    level = models.PositiveSmallIntegerField()
    note = models.CharField(max_length=500, blank=True)
    assessed_at = models.DateTimeField()

    class Meta:
        ordering = ["-assessed_at", "-created_at"]
        constraints = [models.CheckConstraint(condition=Q(level__in=LEVELS), name="emergency_triage_level_range")]


class DoctorAssignment(AppendOnlyRecord):
    """Who treated the patient, and why the visit passed to another doctor."""

    visit = models.ForeignKey(EmergencyVisit, on_delete=models.PROTECT, related_name="doctor_history")
    practitioner = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    reason = models.CharField(max_length=300, blank=True)
    assigned_at = models.DateTimeField()

    class Meta:
        ordering = ["-assigned_at", "-created_at"]


class BedStay(EmergencyRecord):
    """One patient's time on one bed. The two unique constraints rule out double occupancy."""

    visit = models.ForeignKey(EmergencyVisit, on_delete=models.PROTECT, related_name="bed_stays")
    bed = models.ForeignKey(EmergencyBed, on_delete=models.PROTECT, related_name="stays")
    started_at = models.DateTimeField()
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-started_at"]
        constraints = [
            models.UniqueConstraint(fields=["bed"], condition=Q(ended_at__isnull=True), name="emergency_bed_one_patient"),
            models.UniqueConstraint(fields=["visit"], condition=Q(ended_at__isnull=True), name="emergency_visit_one_bed"),
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gte=F("started_at")), name="emergency_stay_end_after_start"),
        ]


class Disposition(AppendOnlyRecord):
    """How the visit ended. One per visit, never changed."""

    class Kind(models.TextChoices):
        DISCHARGE = "discharge", "Discharged"
        ADMIT = "admit", "Admission requested"
        REFER = "refer", "Referred to another facility"
        LAMA = "lama", "Left against medical advice"
        DEATH = "death", "Died"

    visit = models.OneToOneField(EmergencyVisit, on_delete=models.PROTECT, related_name="disposition")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    decided_at = models.DateTimeField()
    summary = models.TextField(help_text="Discharge advice, reason to admit or refer, reason for leaving, or cause of death.")
    follow_up = models.CharField(max_length=300, blank=True)
    referred_to = models.CharField(max_length=200, blank=True)
    risks_explained = models.BooleanField(default=False)
    signed_by_name = models.CharField(max_length=200, blank=True, help_text="Who signed the LAMA form.")
    signed_by_relation = models.CharField(max_length=60, blank=True)
    died_at = models.DateTimeField(null=True, blank=True)
    brought_dead = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~Q(summary=""), name="emergency_disposition_has_summary"),
            models.CheckConstraint(condition=~Q(kind="refer") | ~Q(referred_to=""), name="emergency_refer_has_destination"),
            models.CheckConstraint(
                condition=~Q(kind="lama") | (Q(risks_explained=True) & ~Q(signed_by_name="") & ~Q(signed_by_relation="")),
                name="emergency_lama_is_signed"),
            models.CheckConstraint(
                condition=Q(kind="death", died_at__isnull=False) | (~Q(kind="death") & Q(died_at__isnull=True)),
                name="emergency_death_has_time"),
        ]


class AdmissionRequest(EmergencyRecord):
    """A request for a bed on a ward. IPD accepts it by admitting the patient (ipd.Admission
    points here); until then the doctor can cancel it."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for admission"
        ACCEPTED = "accepted", "Admitted"
        CANCELLED = "cancelled", "Cancelled"

    visit = models.OneToOneField(EmergencyVisit, on_delete=models.PROTECT, related_name="admission_request")
    department = models.ForeignKey("core.Department", on_delete=models.PROTECT, related_name="+")
    requested_by = models.ForeignKey("identity.PractitionerProfile", on_delete=models.PROTECT, related_name="+")
    reason = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    requested_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["requested_at"]
        constraints = [
            models.CheckConstraint(
                condition=(Q(status="cancelled", cancelled_at__isnull=False) & ~Q(cancel_reason=""))
                | (~Q(status="cancelled") & Q(cancelled_at__isnull=True)),
                name="emergency_admission_cancel_has_reason"),
            models.CheckConstraint(
                condition=Q(status="accepted", accepted_at__isnull=False)
                | (~Q(status="accepted") & Q(accepted_at__isnull=True)), name="emergency_admission_accepted_has_time"),
        ]


class MedicoLegalCase(EmergencyRecord):
    """Restricted. Nothing outside the medico-legal endpoints may reveal that a case exists.
    The content is in MedicoLegalVersion: every save adds a version, and after locking
    only addenda can be added."""

    visit = models.OneToOneField(EmergencyVisit, on_delete=models.PROTECT, related_name="medico_legal_case")
    number = models.CharField(max_length=20, editable=False, help_text="e.g. MLC-2083-0000012")
    version = models.PositiveIntegerField(default=0)
    locked_at = models.DateTimeField(null=True, blank=True)
    locked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility", "number"], name="emergency_mlc_number_unique"),
            models.CheckConstraint(
                condition=Q(locked_at__isnull=True, locked_by__isnull=True)
                | Q(locked_at__isnull=False, locked_by__isnull=False),
                name="emergency_mlc_lock_is_complete"),
        ]


class MedicoLegalVersion(AppendOnlyRecord):
    class IncidentType(models.TextChoices):
        ROAD = "road_accident", "Road traffic accident"
        ASSAULT = "assault", "Assault"
        SEXUAL = "sexual_violence", "Sexual violence"
        SELF_HARM = "self_harm", "Self-harm"
        POISONING = "poisoning", "Poisoning"
        BURN = "burn", "Burn"
        FALL = "fall", "Fall"
        WORK = "workplace", "Workplace injury"
        BROUGHT_DEAD = "brought_dead", "Brought dead"
        OTHER = "other", "Other"

    case = models.ForeignKey(MedicoLegalCase, on_delete=models.PROTECT, related_name="versions")
    version = models.PositiveIntegerField()
    incident_type = models.CharField(max_length=20, choices=IncidentType.choices)
    incident_at = models.DateTimeField(null=True, blank=True)
    incident_place = models.CharField(max_length=300, blank=True)
    description = models.TextField(help_text="What happened, as told to the hospital, and by whom.")
    injuries = models.TextField(blank=True)
    brought_by = models.CharField(max_length=200, blank=True)
    police_informed_at = models.DateTimeField(null=True, blank=True)
    police_station = models.CharField(max_length=200, blank=True)
    police_officer = models.CharField(max_length=200, blank=True)
    police_reference = models.CharField(max_length=100, blank=True)

    class Meta:
        ordering = ["-version"]
        constraints = [
            models.UniqueConstraint(fields=["case", "version"], name="emergency_mlc_version_unique"),
            models.CheckConstraint(condition=~Q(description=""), name="emergency_mlc_has_description"),
            models.CheckConstraint(
                condition=Q(police_informed_at__isnull=True) | ~Q(police_station=""), name="emergency_mlc_police_station_named"),
        ]


class MedicoLegalAddendum(AppendOnlyRecord):
    case = models.ForeignKey(MedicoLegalCase, on_delete=models.PROTECT, related_name="addenda")
    text = models.TextField()

    class Meta:
        ordering = ["created_at"]
        constraints = [models.CheckConstraint(condition=~Q(text=""), name="emergency_mlc_addendum_not_empty")]
