from decimal import Decimal
import re

from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import LabObservation, LabOrder, LabParameter, LabResultSet
from .result_selectors import RESULT_STATES, WORKFLOW_STATES
from .review_serializers import AvailableReviewData
from .serializers import RevisionInput, StrictSerializer


class WorklistQuery(StrictSerializer):
    accession = serializers.CharField(max_length=64, required=False)
    performing_department_id = serializers.IntegerField(min_value=1, required=False)
    test_id = serializers.UUIDField(required=False)
    category_id = serializers.UUIDField(required=False)
    priority = serializers.ChoiceField(choices=LabOrder.Priority.choices, required=False)
    collection_date = serializers.DateField(required=False)
    receipt_date = serializers.DateField(required=False)
    ready_for_testing = serializers.BooleanField(required=False)
    assigned_to_id = serializers.IntegerField(min_value=1, required=False)
    workflow_status = serializers.ChoiceField(choices=WORKFLOW_STATES, required=False)
    result_status = serializers.ChoiceField(choices=RESULT_STATES, required=False)


class BenchAssignmentInput(RevisionInput):
    assignee_id = serializers.IntegerField(min_value=1)


@extend_schema_field({"type": "string", "pattern": r"^-?[0-9]{1,12}(\.[0-9]{1,8})?$", "example": "1.20"})
class ExactDecimalField(serializers.Field):
    def to_internal_value(self, data):
        if not isinstance(data, str) or not re.fullmatch(r"-?[0-9]{1,12}(\.[0-9]{1,8})?", data):
            raise serializers.ValidationError("Supply the decimal as a plain decimal string.")
        return data, Decimal(data)


class ObservedTextField(serializers.CharField):
    def to_internal_value(self, data):
        if not isinstance(data, str):
            raise serializers.ValidationError("Supply a JSON string.")
        return super().to_internal_value(data)


class ObservationInput(StrictSerializer):
    parameter_id = serializers.UUIDField()
    numeric_value = ExactDecimalField(required=False)
    unit_id = serializers.UUIDField(required=False)
    coded_value = ObservedTextField(max_length=32, trim_whitespace=False, required=False)
    text_value = ObservedTextField(max_length=1000, trim_whitespace=False, required=False)
    unavailable_reason = serializers.ChoiceField(choices=LabObservation.UnavailableReason.choices, required=False)
    sample_assignment_ids = serializers.ListField(child=serializers.UUIDField(), max_length=100, default=list)


class EditResultInput(RevisionInput):
    observations = ObservationInput(many=True, max_length=100)


class BenchItemData(serializers.Serializer):
    id = serializers.UUIDField()
    order_id = serializers.UUIDField()
    accession = serializers.CharField(source="order.accession")
    performing_department_id = serializers.IntegerField(source="order.performing_department_id")
    test_id = serializers.UUIDField(source="test_version.test_id")
    test_version_id = serializers.UUIDField()
    test_code = serializers.CharField(source="test_version.test.code")
    specialty = serializers.CharField(source="test_version.test.specialty")
    category_id = serializers.UUIDField(source="test_version.category_id")
    priority = serializers.ChoiceField(source="order.priority", choices=LabOrder.Priority.choices)
    requested_at = serializers.DateTimeField(source="order.requested_at")
    assigned_to_id = serializers.IntegerField(allow_null=True)
    work_revision = serializers.IntegerField()
    ready_for_testing = serializers.BooleanField()
    workflow_status = serializers.ChoiceField(choices=WORKFLOW_STATES)
    result_status = serializers.ChoiceField(choices=RESULT_STATES)


class AcceptedSampleData(serializers.Serializer):
    id = serializers.UUIDField()
    specimen_id = serializers.UUIDField()
    collected_at = serializers.DateTimeField(source="specimen.collected_at")
    requirement_id = serializers.UUIDField()
    specimen_type = serializers.CharField(source="specimen.specimen_type")
    method = serializers.CharField(source="requirement.method")


class BenchParameterData(serializers.ModelSerializer):
    unit_id = serializers.UUIDField(allow_null=True)
    allowed_values = serializers.ListField(child=serializers.CharField())

    class Meta:
        model = LabParameter
        fields = ("id", "code", "name", "value_type", "unit_id", "precision", "required", "allowed_values")


class BenchDetailData(BenchItemData):
    accepted_samples = AcceptedSampleData(many=True, source="bench_samples")
    parameters = BenchParameterData(many=True, source="test_version.parameters")


class ResultSampleData(AcceptedSampleData):
    id = serializers.UUIDField(source="assignment_id")
    specimen_id = serializers.UUIDField(source="assignment.specimen_id")
    collected_at = serializers.DateTimeField(source="assignment.specimen.collected_at")
    requirement_id = serializers.UUIDField(source="assignment.requirement_id")
    specimen_type = serializers.CharField(source="assignment.specimen.specimen_type")
    method = serializers.CharField(source="assignment.requirement.method")


class ObservationData(serializers.ModelSerializer):
    analyzer_imported = serializers.SerializerMethodField()

    def get_analyzer_imported(self, row) -> bool:
        return row.analyzer_candidate_id is not None

    parameter_id = serializers.UUIDField()
    unit_id = serializers.UUIDField(allow_null=True)
    reference_rule_id = serializers.UUIDField(allow_null=True)
    samples = ResultSampleData(many=True, source="sample_links")

    class Meta:
        model = LabObservation
        fields = ("id", "parameter_id", "generation", "availability", "unavailable_reason", "value_type",
                  "numeric_literal", "coded_value", "text_value", "unit_id", "reference_status",
                  "reference_rule_id", "samples", "analyzer_imported")


class ResultData(AvailableReviewData, serializers.ModelSerializer):
    ordered_test_id = serializers.UUIDField()
    test_version_id = serializers.UUIDField()
    entered_by_id = serializers.IntegerField()
    submitted_by_id = serializers.IntegerField(allow_null=True)
    invalidated_by_id = serializers.UUIDField(allow_null=True)
    supersedes_id = serializers.UUIDField(allow_null=True)
    accepted_samples = ResultSampleData(many=True, source="bench_samples")
    observations = ObservationData(many=True, source="bench_observations")

    class Meta:
        model = LabResultSet
        fields = ("id", "ordered_test_id", "test_version_id", "number", "revision", "state", "source",
                  "entered_by_id", "created_at", "submitted_by_id", "submitted_at", "invalidated_by_id",
                  "supersedes_id", "review_version", "available_actions", "review_eligible", "blocking_reasons",
                  "accepted_samples", "observations")
