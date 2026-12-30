from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .critical_selectors import OUTCOMES, STATUSES, available_actions
from .models import LabCriticalEvent, LabCriticalNotification, LabResultSet
from .serializers import StrictSerializer


class CriticalQuery(StrictSerializer):
    audience = serializers.ChoiceField(choices=("laboratory", "recipient"), required=False)
    facility_code = serializers.CharField(max_length=20, required=False)
    performing_department_id = serializers.IntegerField(min_value=1, required=False)
    status = serializers.ChoiceField(choices=STATUSES, required=False)
    created_from = serializers.DateField(required=False)
    created_through = serializers.DateField(required=False)
    accession = serializers.CharField(max_length=40, required=False)
    recipient_id = serializers.IntegerField(min_value=1, required=False)
    outcome = serializers.ChoiceField(choices=OUTCOMES, required=False)

    def validate(self, attrs):
        if {"created_from", "created_through"} <= attrs.keys() and attrs["created_from"] > attrs["created_through"]:
            raise serializers.ValidationError("Select a valid notification date interval.")
        return attrs


class CriticalCommandInput(StrictSerializer):
    expected_revision = serializers.IntegerField(min_value=2)
    expected_sequence = serializers.IntegerField(min_value=0)


class CriticalCommunicateInput(CriticalCommandInput):
    scenario = serializers.ChoiceField(choices=("delivered", "failed"))


class CriticalCreatedData(serializers.Serializer):
    created = serializers.IntegerField()


class CriticalNotificationData(serializers.Serializer):
    id = serializers.UUIDField()
    facility_id = serializers.IntegerField()
    department_id = serializers.IntegerField()
    order_id = serializers.UUIDField()
    accession = serializers.CharField(source="order.accession")
    ordered_test_id = serializers.UUIDField()
    result_set_id = serializers.UUIDField()
    result_state = serializers.ChoiceField(choices=LabResultSet.State.choices, source="result_set.state")
    observation_id = serializers.UUIDField()
    rule_id = serializers.UUIDField(allow_null=True)
    predecessor_id = serializers.UUIDField(allow_null=True)
    sealed_revision = serializers.IntegerField()
    sequence = serializers.IntegerField()
    evaluator_version = serializers.IntegerField()
    assessment = serializers.ChoiceField(choices=LabCriticalNotification.Assessment.choices)
    basis = serializers.ChoiceField(choices=LabCriticalNotification.Basis.choices)
    status = serializers.ChoiceField(choices=STATUSES)
    channel = serializers.ChoiceField(choices=("synthetic_in_app",), default="synthetic_in_app", read_only=True)
    responsible_clinician_id = serializers.IntegerField(allow_null=True)
    communication_outcome = serializers.ChoiceField(choices=OUTCOMES, allow_null=True)
    communication_at = serializers.DateTimeField(allow_null=True)
    communication_actor_id = serializers.IntegerField(allow_null=True)
    acknowledgment_at = serializers.DateTimeField(allow_null=True)
    acknowledgment_actor_id = serializers.IntegerField(allow_null=True)
    correction_review_required = serializers.BooleanField()
    created_at = serializers.DateTimeField()
    available_actions = serializers.SerializerMethodField()

    @extend_schema_field(serializers.ListField(child=serializers.ChoiceField(choices=("communicate", "acknowledge"))))
    def get_available_actions(self, row):
        return available_actions(row, self.context["inbox"])


class CriticalHistoryData(serializers.ModelSerializer):
    notification_id = serializers.UUIDField()
    actor_id = serializers.IntegerField()
    recipient_id = serializers.IntegerField(allow_null=True)
    review_decision_id = serializers.UUIDField(allow_null=True)
    replacement_id = serializers.UUIDField(allow_null=True)
    specimen_event_id = serializers.UUIDField(allow_null=True)
    channel = serializers.SerializerMethodField()

    @extend_schema_field(serializers.ChoiceField(choices=("synthetic_in_app",), allow_null=True))
    def get_channel(self, row):
        return "synthetic_in_app" if row.idempotency_key else None

    class Meta:
        model = LabCriticalEvent
        fields = ("id", "notification_id", "kind", "sequence", "actor_id", "recipient_id", "created_at", "channel",
                  "review_decision_id", "replacement_id", "specimen_event_id")
