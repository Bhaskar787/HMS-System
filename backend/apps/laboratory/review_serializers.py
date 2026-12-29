from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import LabResultSet, LabReviewDecision
from .review_selectors import BLOCKER_CODES, STATUS_FILTERS, review_availability
from .serializers import StrictSerializer


class ReviewQueueQuery(StrictSerializer):
    status = serializers.ChoiceField(choices=STATUS_FILTERS, required=False)
    accession = serializers.CharField(max_length=40, required=False)
    performing_department_id = serializers.IntegerField(min_value=1, required=False)
    submitted_from = serializers.DateField(required=False)
    submitted_through = serializers.DateField(required=False)

    def validate(self, attrs):
        if {"submitted_from", "submitted_through"} <= attrs.keys() and attrs["submitted_from"] > attrs["submitted_through"]:
            raise serializers.ValidationError("Select a valid submission date interval.")
        return attrs


class ReviewVersionInput(StrictSerializer):
    expected_revision = serializers.IntegerField(min_value=2)
    expected_review_version = serializers.IntegerField(min_value=0, max_value=2)


class ReturnReviewInput(ReviewVersionInput):
    reason = serializers.ChoiceField(choices=LabReviewDecision.Reason.choices)


class AuthorizeReviewInput(ReviewVersionInput):
    confirmation = serializers.CharField(max_length=128, trim_whitespace=False)
    confirmed = serializers.BooleanField()

    def validate_confirmed(self, value):
        if value is not True:
            raise serializers.ValidationError("Explicit authorization confirmation is required.")
        return value


class AuthorizationPreviewData(ReviewVersionInput):
    confirmation = serializers.CharField(max_length=128)


class ReviewDecisionData(serializers.ModelSerializer):
    result_set_id = serializers.UUIDField()
    reviewer_id = serializers.IntegerField()
    practitioner_id = serializers.IntegerField()
    facility_id = serializers.IntegerField()
    department_id = serializers.IntegerField()
    decided_at = serializers.DateTimeField(source="created_at")

    class Meta:
        model = LabReviewDecision
        fields = ("id", "result_set_id", "result_number", "sealed_revision", "sequence", "action", "reviewer_id",
                  "practitioner_id", "professional_role", "facility_id", "department_id", "reason", "decided_at")


class AvailableReviewData(serializers.Serializer):
    available_actions = serializers.SerializerMethodField()
    review_eligible = serializers.SerializerMethodField()
    blocking_reasons = serializers.SerializerMethodField()

    def _availability(self, row):
        return review_availability(row, self.context["actor_id"], self.context["review_permissions"])

    @extend_schema_field(serializers.ListField(child=serializers.ChoiceField(choices=LabReviewDecision.Action.choices)))
    def get_available_actions(self, row):
        return self._availability(row)[0]

    @extend_schema_field(serializers.BooleanField())
    def get_review_eligible(self, row):
        actions = self._availability(row)[0]
        return LabReviewDecision.Action.VERIFY in actions or LabReviewDecision.Action.AUTHORIZE in actions

    @extend_schema_field(serializers.ListField(child=serializers.ChoiceField(choices=BLOCKER_CODES)))
    def get_blocking_reasons(self, row):
        return self._availability(row)[1]


class ReviewQueueData(AvailableReviewData):
    id = serializers.UUIDField()
    item_id = serializers.UUIDField(source="ordered_test_id")
    accession = serializers.CharField(source="ordered_test.order.accession")
    performing_department_id = serializers.IntegerField(source="ordered_test.order.performing_department_id")
    test_code = serializers.CharField(source="ordered_test.test_version.test.code")
    state = serializers.ChoiceField(choices=LabResultSet.State.choices)
    number = serializers.IntegerField()
    revision = serializers.IntegerField()
    review_version = serializers.IntegerField()
    submitted_at = serializers.DateTimeField()
    invalidated_by_id = serializers.UUIDField(allow_null=True)
