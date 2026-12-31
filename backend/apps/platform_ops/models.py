"""Phase 4 platform models: Transactional Outbox, Edge Sync, and Governed AI Pilots."""
import uuid

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.errors import AppendOnlyError
from apps.core.models import AuditedModel, Facility, Tenant, TimeStampedModel
from apps.core.tenant_context import TenantScopedManager, TenantScopedManagerMixin


class TenantOwnedMixin(models.Model):
    tenant = models.ForeignKey(Tenant, on_delete=models.PROTECT, related_name="+")
    facility = models.ForeignKey(Facility, on_delete=models.PROTECT, related_name="+")

    objects = TenantScopedManager()
    unscoped = models.Manager()

    class Meta:
        abstract = True

    def _sync_tenant(self):
        if self.tenant_id is None and self.facility_id:
            self.tenant_id = self.facility.tenant_id

    def save(self, *args, **kwargs):
        self._sync_tenant()
        return super().save(*args, **kwargs)


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError("Platform audit and delivery logs are append-only.")

    def delete(self):
        raise AppendOnlyError("Platform audit and delivery logs cannot be deleted.")

    def bulk_update(self, objs, fields, batch_size=None):
        raise AppendOnlyError("Platform audit and delivery logs cannot be bulk updated.")


class TenantAppendOnlyManager(TenantScopedManagerMixin, models.Manager.from_queryset(AppendOnlyQuerySet)):
    pass


# ---------------------------------------------------------------- 4.1 Outbox & Event Bus


class OutboxEventQuerySet(models.QuerySet):
    def delete(self):
        raise AppendOnlyError("Outbox events are append-only and cannot be deleted.")


class TenantOutboxEventManager(TenantScopedManagerMixin, models.Manager.from_queryset(OutboxEventQuerySet)):
    pass


class OutboxEvent(TenantOwnedMixin, TimeStampedModel):
    """Append-only transactional outbox event envelope. Delivery state transitions
    are tracked without ever mutating the event payload or identity."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        DELIVERED = "delivered", "Delivered"
        FAILED = "failed", "Failed (retrying)"
        DEAD_LETTER = "dead_letter", "Dead letter"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    event_type = models.CharField(max_length=80, db_index=True)
    schema_version = models.PositiveSmallIntegerField(default=1)
    aggregate_type = models.CharField(max_length=60)
    aggregate_id = models.CharField(max_length=80)
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveIntegerField(default=0)
    next_retry_at = models.DateTimeField(null=True, blank=True, db_index=True)
    last_error = models.CharField(max_length=300, blank=True)
    delivered_at = models.DateTimeField(null=True, blank=True)

    objects = TenantOutboxEventManager()
    unscoped = OutboxEventQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [
            models.Index(fields=["facility", "status", "next_retry_at"], name="plat_outbox_relay_idx"),
            models.Index(fields=["facility", "event_type", "-created_at"], name="plat_outbox_type_idx"),
        ]
        constraints = [
            models.CheckConstraint(condition=~Q(event_type=""), name="plat_outbox_event_type_set"),
            models.CheckConstraint(condition=~Q(aggregate_type="") & ~Q(aggregate_id=""), name="plat_outbox_agg_set"),
        ]

    def save(self, *args, **kwargs):
        self._sync_tenant()
        if not self._state.adding:
            old = OutboxEvent.unscoped.filter(pk=self.pk).values(
                "tenant_id", "facility_id", "event_id", "event_type",
                "schema_version", "aggregate_type", "aggregate_id", "payload",
            ).first()
            if old and any(getattr(self, f) != old[f] for f in old):
                raise AppendOnlyError("Outbox event envelope fields are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Outbox events cannot be deleted.")


class WebhookSubscription(TenantOwnedMixin, AuditedModel):
    """Facility-configured webhook target and HMAC key reference (never raw secrets)."""

    class DeliveryMode(models.TextChoices):
        DRY_RUN = "dry_run", "Dry-run adapter"
        WEBHOOK = "webhook", "Signed HTTP webhook"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField(max_length=120)
    target_url = models.URLField(max_length=300)
    event_types = models.JSONField(default=list)
    signing_secret_digest = models.CharField(max_length=64, blank=True)
    signing_key_ref = models.CharField(max_length=80, blank=True)
    delivery_mode = models.CharField(max_length=16, choices=DeliveryMode.choices, default=DeliveryMode.DRY_RUN)
    max_attempts = models.PositiveSmallIntegerField(default=5)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name", "-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "name"], name="plat_webhook_name_unique"),
            models.CheckConstraint(condition=Q(max_attempts__gte=1, max_attempts__lte=20), name="plat_webhook_max_att"),
        ]


class EventDeliveryLog(TenantOwnedMixin, TimeStampedModel):
    """Append-only delivery attempt log per outbox event."""

    class Outcome(models.TextChoices):
        DELIVERED = "delivered", "Delivered"
        FAILED = "failed", "Failed"
        DEAD_LETTER = "dead_letter", "Dead letter"
        SKIPPED = "skipped", "Skipped (no matching subscription)"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(OutboxEvent, on_delete=models.PROTECT, related_name="delivery_logs")
    subscription = models.ForeignKey(
        WebhookSubscription, null=True, blank=True, on_delete=models.PROTECT, related_name="delivery_logs"
    )
    attempt_no = models.PositiveIntegerField()
    outcome = models.CharField(max_length=16, choices=Outcome.choices)
    response_code = models.PositiveSmallIntegerField(null=True, blank=True)
    signature_header = models.CharField(max_length=128, blank=True)
    detail = models.CharField(max_length=300, blank=True)

    objects = TenantAppendOnlyManager()
    unscoped = AppendOnlyQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["event", "-created_at"], name="plat_delivery_event_idx")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("Event delivery logs are append-only.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("Event delivery logs cannot be deleted.")


# ---------------------------------------------------------------- 4.2 Edge Node & Downtime Pack


class EdgeNode(TenantOwnedMixin, AuditedModel):
    """Registered on-site edge appliance for local printing, analyzer buffering, and downtime sync."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=32)
    name = models.CharField(max_length=160)
    key_fingerprint = models.CharField(max_length=64)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.ACTIVE)
    last_heartbeat_at = models.DateTimeField(null=True, blank=True)
    software_version = models.CharField(max_length=40, blank=True)
    capabilities = models.JSONField(default=list)

    class Meta:
        ordering = ["code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="plat_edge_node_code_unique"),
            models.CheckConstraint(condition=~Q(code="") & ~Q(key_fingerprint=""), name="plat_edge_node_valid"),
        ]


class ZplTemplate(TenantOwnedMixin, AuditedModel):
    """Facility-configured ZPL thermal/barcode label template rendered with safe escaping."""

    class Kind(models.TextChoices):
        WRISTBAND = "wristband", "Patient wristband"
        SPECIMEN_BARCODE = "specimen_barcode", "Specimen barcode"
        PHARMACY_LABEL = "pharmacy_label", "Pharmacy label"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(max_length=40)
    name = models.CharField(max_length=160)
    kind = models.CharField(max_length=24, choices=Kind.choices)
    template_body = models.TextField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["kind", "code"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "code"], name="plat_zpl_code_unique"),
            models.CheckConstraint(condition=~Q(code="") & ~Q(template_body=""), name="plat_zpl_valid"),
        ]


class EdgeQueueItem(TenantOwnedMixin, AuditedModel):
    """Idempotent analyzer/edge store-and-forward queue item."""

    class Status(models.TextChoices):
        QUEUED = "queued", "Queued"
        INGESTED = "ingested", "Ingested"
        DUPLICATE = "duplicate", "Duplicate"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    edge_node = models.ForeignKey(EdgeNode, on_delete=models.PROTECT, related_name="queue_items")
    client_batch_id = models.CharField(max_length=80)
    payload_hash = models.CharField(max_length=64)
    source_type = models.CharField(max_length=32, default="analyzer")
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=16, choices=Status.choices, default=Status.QUEUED)
    error_detail = models.CharField(max_length=300, blank=True)
    ingested_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(
                fields=["facility", "edge_node", "client_batch_id"],
                name="plat_edge_batch_idempotent",
            ),
        ]


class DowntimeSnapshot(TenantOwnedMixin, AuditedModel):
    """Signed downtime export pack containing active IPD census, allergies, and active MAR orders."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    edge_node = models.ForeignKey(
        EdgeNode, null=True, blank=True, on_delete=models.PROTECT, related_name="snapshots"
    )
    snapshot_hash = models.CharField(max_length=64)
    signature_metadata = models.JSONField(default=dict)
    summary = models.JSONField(default=dict)
    payload = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at", "-id"]


class DowntimeBackEntry(TenantOwnedMixin, AuditedModel):
    """Offline-recorded clinical entry uploaded on reconnect for conflict check and staff review."""

    class EntryKind(models.TextChoices):
        VITALS = "vitals", "Vitals"
        NOTE = "note", "Clinical note"
        TRIAGE = "triage", "Triage"

    class Status(models.TextChoices):
        PENDING_REVIEW = "pending_review", "Pending review"
        COMMITTED = "committed", "Committed"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    edge_node = models.ForeignKey(
        EdgeNode, null=True, blank=True, on_delete=models.PROTECT, related_name="back_entries"
    )
    client_entry_id = models.CharField(max_length=80)
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="downtime_back_entries")
    encounter = models.ForeignKey("emr.Encounter", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    entry_kind = models.CharField(max_length=16, choices=EntryKind.choices)
    recorded_at = models.DateTimeField()
    payload = models.JSONField(default=dict)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING_REVIEW)
    conflict_detected = models.BooleanField(default=False)
    conflict_detail = models.CharField(max_length=300, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)
    committed_record_ref = models.CharField(max_length=120, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "client_entry_id"], name="plat_downtime_entry_unique"),
            models.CheckConstraint(
                condition=(Q(status="pending_review", reviewed_at__isnull=True, reviewed_by__isnull=True))
                | (~Q(status="pending_review") & Q(reviewed_at__isnull=False, reviewed_by__isnull=False)),
                name="plat_downtime_review_complete",
            ),
        ]
        indexes = [models.Index(fields=["facility", "status", "-created_at"], name="plat_downtime_status_idx")]


# ---------------------------------------------------------------- 4.4 Governed AI Pilots


class AiFacilityConfig(TenantOwnedMixin, AuditedModel):
    """Facility-level opt-in and adapter settings for governed AI pilots."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pilots_enabled = models.BooleanField(default=False)
    enabled_pilots = models.JSONField(default=list)
    adapter_version = models.CharField(max_length=64, default="deterministic-rules-v1")
    forecast_window_days = models.PositiveSmallIntegerField(default=30)
    forecast_horizon_days = models.PositiveSmallIntegerField(default=14)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["facility"], name="plat_ai_config_per_facility"),
            models.CheckConstraint(
                condition=Q(forecast_window_days__gte=1, forecast_window_days__lte=365)
                & Q(forecast_horizon_days__gte=1, forecast_horizon_days__lte=180),
                name="plat_ai_forecast_window_valid",
            ),
        ]


class AiConsent(TenantOwnedMixin, AuditedModel):
    """Per-patient AI opt-in consent required before generating patient-scoped drafts."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    patient = models.ForeignKey("patients.Patient", on_delete=models.PROTECT, related_name="ai_consents")
    is_granted = models.BooleanField(default=False)
    granted_at = models.DateTimeField(null=True, blank=True)
    withdrawn_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=250, blank=True)

    class Meta:
        ordering = ["-updated_at"]
        constraints = [
            models.UniqueConstraint(fields=["facility", "patient"], name="plat_ai_consent_unique"),
        ]


class AiSuggestion(TenantOwnedMixin, AuditedModel):
    """Human-in-the-loop AI draft suggestion; never auto-committed as final clinical truth."""

    class PilotType(models.TextChoices):
        CONSULTATION_NOTE = "consultation_note", "Consultation SOAP draft"
        ICD_CODING = "icd_coding", "ICD coding suggestion"
        CLAIM_SCRUB = "claim_scrub", "Claim-scrubbing pre-check"
        DEMAND_FORECAST = "demand_forecast", "Pharmacy/reagent demand forecast"

    class Status(models.TextChoices):
        PENDING_REVIEW = "pending_review", "Pending clinician/staff review"
        ACCEPTED = "accepted", "Accepted"
        EDITED_AND_ACCEPTED = "edited_and_accepted", "Edited and accepted"
        REJECTED = "rejected", "Rejected"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pilot_type = models.CharField(max_length=24, choices=PilotType.choices)
    patient = models.ForeignKey(
        "patients.Patient", null=True, blank=True, on_delete=models.PROTECT, related_name="ai_suggestions"
    )
    encounter = models.ForeignKey("emr.Encounter", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    invoice = models.ForeignKey("billing.Invoice", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=24, choices=Status.choices, default=Status.PENDING_REVIEW)
    adapter_version = models.CharField(max_length=64)
    requires_human_signoff = models.BooleanField(default=True)
    suggested_payload = models.JSONField(default=dict)
    edited_payload = models.JSONField(null=True, blank=True)
    decision_note = models.CharField(max_length=300, blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["facility", "pilot_type", "status"], name="plat_ai_suggestion_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(status="pending_review", reviewed_at__isnull=True, reviewed_by__isnull=True)
                | (~Q(status="pending_review") & Q(reviewed_at__isnull=False, reviewed_by__isnull=False)),
                name="plat_ai_review_complete",
            ),
            models.CheckConstraint(
                condition=~Q(status="rejected") | ~Q(decision_note=""),
                name="plat_ai_reject_has_note",
            ),
        ]


class AiAuditLog(TenantOwnedMixin, TimeStampedModel):
    """Immutable AI governance audit record (actor, adapter version, consent, human decision)."""

    class HumanDecision(models.TextChoices):
        GENERATED = "generated", "Draft generated"
        ACCEPTED = "accepted", "Accepted"
        EDITED_AND_ACCEPTED = "edited_and_accepted", "Edited and accepted"
        REJECTED = "rejected", "Rejected"
        DENIED = "denied", "Blocked by governance/consent"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    suggestion = models.ForeignKey(
        AiSuggestion, null=True, blank=True, on_delete=models.PROTECT, related_name="audit_logs"
    )
    patient = models.ForeignKey("patients.Patient", null=True, blank=True, on_delete=models.PROTECT, related_name="+")
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    model_version = models.CharField(max_length=64)
    prompt_category = models.CharField(max_length=32)
    consent_checked = models.BooleanField(default=False)
    consent_granted = models.BooleanField(default=False)
    human_decision = models.CharField(max_length=24, choices=HumanDecision.choices)
    metadata = models.JSONField(default=dict)

    objects = TenantAppendOnlyManager()
    unscoped = AppendOnlyQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["facility", "-created_at"], name="plat_ai_audit_idx")]

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError("AI audit logs are immutable.")
        return super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError("AI audit logs cannot be deleted.")
