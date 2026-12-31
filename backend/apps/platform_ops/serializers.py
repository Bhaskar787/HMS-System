from rest_framework import serializers

from .models import (
    AiAuditLog,
    AiConsent,
    AiFacilityConfig,
    AiSuggestion,
    DowntimeBackEntry,
    DowntimeSnapshot,
    EdgeNode,
    EdgeQueueItem,
    EventDeliveryLog,
    OutboxEvent,
    WebhookSubscription,
    ZplTemplate,
)


# ---------------------------------------------------------------- Outbox


class EventDeliveryLogSerializer(serializers.ModelSerializer):
    subscription_name = serializers.CharField(source="subscription.name", read_only=True, default=None)

    class Meta:
        model = EventDeliveryLog
        fields = (
            "id",
            "subscription",
            "subscription_name",
            "attempt_no",
            "outcome",
            "response_code",
            "signature_header",
            "detail",
            "created_at",
        )


class OutboxEventSerializer(serializers.ModelSerializer):
    delivery_logs = EventDeliveryLogSerializer(many=True, read_only=True)

    class Meta:
        model = OutboxEvent
        fields = (
            "id",
            "event_id",
            "event_type",
            "schema_version",
            "aggregate_type",
            "aggregate_id",
            "payload",
            "status",
            "attempts",
            "next_retry_at",
            "last_error",
            "delivered_at",
            "created_at",
            "delivery_logs",
        )


class WebhookSubscriptionSerializer(serializers.ModelSerializer):
    class Meta:
        model = WebhookSubscription
        fields = (
            "id",
            "name",
            "target_url",
            "event_types",
            "signing_key_ref",
            "delivery_mode",
            "max_attempts",
            "is_active",
            "created_at",
        )


class WebhookSubscriptionCreateSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=120)
    target_url = serializers.URLField(max_length=300)
    event_types = serializers.ListField(child=serializers.CharField(max_length=80), min_length=1)
    signing_secret = serializers.CharField(max_length=256, required=False, allow_blank=True, write_only=True)
    signing_key_ref = serializers.CharField(max_length=80, required=False, allow_blank=True)
    delivery_mode = serializers.ChoiceField(
        choices=WebhookSubscription.DeliveryMode.choices,
        default=WebhookSubscription.DeliveryMode.DRY_RUN,
    )
    max_attempts = serializers.IntegerField(min_value=1, max_value=20, default=5)


class OutboxRelayRequestSerializer(serializers.Serializer):
    limit = serializers.IntegerField(min_value=1, max_value=200, default=50)


class OutboxRelayResponseSerializer(serializers.Serializer):
    processed = serializers.IntegerField()
    delivered = serializers.IntegerField()
    failed = serializers.IntegerField()
    dead_letter = serializers.IntegerField()
    skipped = serializers.IntegerField()


class OutboxReplayResponseSerializer(serializers.Serializer):
    requeued = serializers.BooleanField()
    event = OutboxEventSerializer()


# ---------------------------------------------------------------- Edge


class EdgeNodeSerializer(serializers.ModelSerializer):
    class Meta:
        model = EdgeNode
        fields = (
            "id",
            "code",
            "name",
            "key_fingerprint",
            "status",
            "last_heartbeat_at",
            "software_version",
            "capabilities",
            "created_at",
        )


class EdgeNodeCreateSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=32)
    name = serializers.CharField(max_length=160)
    key_material = serializers.CharField(max_length=256, required=False, allow_blank=True, write_only=True)
    key_fingerprint = serializers.CharField(max_length=64, required=False, allow_blank=True)
    software_version = serializers.CharField(max_length=40, required=False, allow_blank=True)
    capabilities = serializers.ListField(child=serializers.CharField(max_length=64), required=False, default=list)


class EdgeHeartbeatSerializer(serializers.Serializer):
    node_code = serializers.CharField(max_length=32)
    software_version = serializers.CharField(max_length=40, required=False, allow_blank=True)
    capabilities = serializers.ListField(child=serializers.CharField(max_length=64), required=False)


class ZplTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ZplTemplate
        fields = ("id", "code", "name", "kind", "template_body", "is_active", "created_at")


class ZplTemplateCreateSerializer(serializers.Serializer):
    code = serializers.CharField(max_length=40)
    name = serializers.CharField(max_length=160)
    kind = serializers.ChoiceField(choices=ZplTemplate.Kind.choices)
    template_body = serializers.CharField()
    is_active = serializers.BooleanField(default=True)


class ZplRenderRequestSerializer(serializers.Serializer):
    context = serializers.DictField(child=serializers.CharField(allow_blank=True), default=dict)


class ZplRenderResponseSerializer(serializers.Serializer):
    template_id = serializers.UUIDField()
    code = serializers.CharField()
    kind = serializers.ChoiceField(choices=ZplTemplate.Kind.choices)
    zpl = serializers.CharField()
    sanitized_keys = serializers.ListField(child=serializers.CharField())


class EdgeQueueItemSerializer(serializers.ModelSerializer):
    node_code = serializers.CharField(source="edge_node.code", read_only=True)

    class Meta:
        model = EdgeQueueItem
        fields = (
            "id",
            "edge_node",
            "node_code",
            "client_batch_id",
            "payload_hash",
            "source_type",
            "payload",
            "status",
            "error_detail",
            "ingested_at",
            "created_at",
        )


class EdgeBatchIngestSerializer(serializers.Serializer):
    node_code = serializers.CharField(max_length=32)
    client_batch_id = serializers.CharField(max_length=80)
    source_type = serializers.CharField(max_length=32, default="analyzer")
    payload = serializers.DictField()


class EdgeBatchIngestResponseSerializer(serializers.Serializer):
    duplicate = serializers.BooleanField()
    item = EdgeQueueItemSerializer()


class DowntimeSnapshotSerializer(serializers.ModelSerializer):
    node_code = serializers.CharField(source="edge_node.code", read_only=True, default=None)

    class Meta:
        model = DowntimeSnapshot
        fields = (
            "id",
            "edge_node",
            "node_code",
            "snapshot_hash",
            "signature_metadata",
            "summary",
            "payload",
            "created_at",
        )


class DowntimeSnapshotRequestSerializer(serializers.Serializer):
    node_code = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")


class DowntimeBackEntrySerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)

    class Meta:
        model = DowntimeBackEntry
        fields = (
            "id",
            "edge_node",
            "client_entry_id",
            "patient",
            "patient_uhid",
            "patient_name",
            "encounter",
            "entry_kind",
            "recorded_at",
            "payload",
            "status",
            "conflict_detected",
            "conflict_detail",
            "reviewed_by",
            "reviewed_at",
            "review_note",
            "committed_record_ref",
            "created_at",
        )


class DowntimeBackEntryCreateSerializer(serializers.Serializer):
    client_entry_id = serializers.CharField(max_length=80)
    patient_id = serializers.UUIDField()
    encounter_id = serializers.IntegerField(required=False, allow_null=True)
    node_code = serializers.CharField(max_length=32, required=False, allow_blank=True, default="")
    entry_kind = serializers.ChoiceField(choices=DowntimeBackEntry.EntryKind.choices)
    recorded_at = serializers.DateTimeField()
    payload = serializers.DictField()


class DowntimeBackEntryCreateResponseSerializer(serializers.Serializer):
    duplicate = serializers.BooleanField()
    entry = DowntimeBackEntrySerializer()


class DowntimeBackEntryReviewSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(choices=(("commit", "Commit"), ("reject", "Reject")))
    review_note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


# ---------------------------------------------------------------- FHIR


class FhirJsonSerializer(serializers.Serializer):
    resourceType = serializers.CharField()


# ---------------------------------------------------------------- AI Pilots


class AiFacilityConfigSerializer(serializers.ModelSerializer):
    class Meta:
        model = AiFacilityConfig
        fields = (
            "id",
            "pilots_enabled",
            "enabled_pilots",
            "adapter_version",
            "forecast_window_days",
            "forecast_horizon_days",
            "updated_at",
        )


class AiFacilityConfigInputSerializer(serializers.Serializer):
    pilots_enabled = serializers.BooleanField()
    enabled_pilots = serializers.ListField(
        child=serializers.ChoiceField(choices=AiSuggestion.PilotType.choices), default=list
    )
    adapter_version = serializers.CharField(max_length=64, default="deterministic-rules-v1")
    forecast_window_days = serializers.IntegerField(min_value=1, max_value=365, default=30)
    forecast_horizon_days = serializers.IntegerField(min_value=1, max_value=180, default=14)


class AiConsentSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True)
    patient_name = serializers.CharField(source="patient.name", read_only=True)

    class Meta:
        model = AiConsent
        fields = (
            "id",
            "patient",
            "patient_uhid",
            "patient_name",
            "is_granted",
            "granted_at",
            "withdrawn_at",
            "note",
            "updated_at",
        )


class AiConsentInputSerializer(serializers.Serializer):
    patient_id = serializers.UUIDField()
    is_granted = serializers.BooleanField()
    note = serializers.CharField(max_length=250, required=False, allow_blank=True, default="")


class AiSuggestionSerializer(serializers.ModelSerializer):
    patient_uhid = serializers.CharField(source="patient.uhid", read_only=True, default=None)
    patient_name = serializers.CharField(source="patient.name", read_only=True, default=None)

    class Meta:
        model = AiSuggestion
        fields = (
            "id",
            "pilot_type",
            "patient",
            "patient_uhid",
            "patient_name",
            "encounter",
            "invoice",
            "status",
            "adapter_version",
            "requires_human_signoff",
            "suggested_payload",
            "edited_payload",
            "decision_note",
            "reviewed_by",
            "reviewed_at",
            "created_at",
        )


class AiGenerateDraftSerializer(serializers.Serializer):
    pilot_type = serializers.ChoiceField(choices=AiSuggestion.PilotType.choices)
    encounter_id = serializers.IntegerField(required=False, allow_null=True)
    invoice_id = serializers.UUIDField(required=False, allow_null=True)
    complaint = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")
    query_text = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class AiSuggestionReviewSerializer(serializers.Serializer):
    decision = serializers.ChoiceField(
        choices=(
            (AiSuggestion.Status.ACCEPTED, "Accepted"),
            (AiSuggestion.Status.EDITED_AND_ACCEPTED, "Edited and accepted"),
            (AiSuggestion.Status.REJECTED, "Rejected"),
        )
    )
    edited_payload = serializers.DictField(required=False, allow_null=True)
    decision_note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class AiAuditLogSerializer(serializers.ModelSerializer):
    actor_username = serializers.CharField(source="actor.username", read_only=True, default=None)

    class Meta:
        model = AiAuditLog
        fields = (
            "id",
            "suggestion",
            "patient",
            "actor",
            "actor_username",
            "model_version",
            "prompt_category",
            "consent_checked",
            "consent_granted",
            "human_decision",
            "metadata",
            "created_at",
        )
