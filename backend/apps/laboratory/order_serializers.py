from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import LabOrder, LabOrderedTest
from .serializers import RevisionInput, StrictSerializer


class RequestedTest(StrictSerializer):
    test_version_id = serializers.UUIDField()
    optional_member_version_ids = serializers.ListField(child=serializers.UUIDField(), max_length=100, default=list)

    def validate_optional_member_version_ids(self, values):
        if len(values) != len(set(values)):
            raise serializers.ValidationError("Optional member versions must be unique per panel request.")
        return values


class SubmitOrder(StrictSerializer):
    patient_id = serializers.UUIDField()
    encounter_id = serializers.IntegerField(min_value=1, required=False)
    priority = serializers.ChoiceField(choices=LabOrder.Priority.choices, default=LabOrder.Priority.ROUTINE)
    clinical_context = serializers.CharField(max_length=280, allow_blank=True, default="")
    tests = RequestedTest(many=True, min_length=1, max_length=30)


class RequestOrderCancellation(RevisionInput):
    reason = serializers.ChoiceField(choices=LabOrder.CancellationReason.choices)


class OrderQuery(StrictSerializer):
    encounter_id = serializers.IntegerField(min_value=1, required=False)
    scope = serializers.ChoiceField(choices=("clinical", "worklist"))
    status = serializers.ChoiceField(choices=LabOrder.Status.choices, required=False)
    priority = serializers.ChoiceField(choices=LabOrder.Priority.choices, required=False)
    accession = serializers.RegexField(r"^LIS-[A-Z0-9][A-Z0-9_-]{0,9}-[0-9]{8,19}$", required=False, max_length=40)


class OrderScopeQuery(StrictSerializer):
    scope = serializers.ChoiceField(choices=("clinical", "worklist"))


class OrderSummary(serializers.ModelSerializer):
    patient = serializers.UUIDField(source="patient_id", read_only=True)

    class Meta:
        model = LabOrder
        fields = ("id", "accession", "patient", "requesting_department", "performing_department",
                  "ordering_practitioner", "requested_at", "priority", "status", "revision")
        read_only_fields = fields


class OrderedTestData(serializers.ModelSerializer):
    ready_for_testing = serializers.BooleanField(read_only=True)
    test_version = serializers.UUIDField(source="test_version_id", read_only=True)
    parent = serializers.UUIDField(source="parent_id", read_only=True, allow_null=True)
    panel_member = serializers.UUIDField(source="panel_member_id", read_only=True, allow_null=True)
    test_code = serializers.CharField(source="test_version.test.code", read_only=True)
    test_name = serializers.CharField(source="test_version.name", read_only=True)

    class Meta:
        model = LabOrderedTest
        fields = ("id", "test_version", "test_code", "test_name", "kind", "position", "parent", "panel_member", "ready_for_testing")
        read_only_fields = fields


class OrderData(OrderSummary):
    items = OrderedTestData(many=True, read_only=True)
    specimen_ready = serializers.SerializerMethodField()
    specimen_statuses = serializers.SerializerMethodField()

    @extend_schema_field(serializers.ListField(child=serializers.CharField()))
    def get_specimen_statuses(self, order):
        return list(order.specimens.order_by("collected_at").values_list("status", flat=True))

    @extend_schema_field(serializers.BooleanField)
    def get_specimen_ready(self, order):
        tests = [item for item in order.items.all() if item.kind == LabOrderedTest.Kind.TEST]
        return order.status == LabOrder.Status.IN_PROGRESS and bool(tests) and all(
            item.ready_for_testing for item in tests)


    class Meta(OrderSummary.Meta):
        fields = OrderSummary.Meta.fields + (
            "clinical_context", "encounter", "placed_by", "source", "source_request_id", "cancellation_reason",
            "cancellation_requested_at", "cancellation_requested_by", "cancelled_at", "cancelled_by", "items", "specimen_ready", "specimen_statuses",
        )
        read_only_fields = fields
