"""Scoped analyzer inbox, immutable validation history and deliberate import."""
from django.db import transaction
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.response import Response

from . import analyzer_review as review
from .analyzer_views import AnalyzerView
from .models import LabAnalyzerMessage, LabAnalyzerReviewAttempt
from .order_views import ORDER_CONTEXT
from .serializers import StrictSerializer
from .views import CataloguePagination, _responses


class InboxQuery(StrictSerializer):
    instrument_id = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=("pending", "validated", "quarantined", "imported"), required=False)


class MessageData(serializers.ModelSerializer):
    instrument_id = serializers.UUIDField()
    profile_id = serializers.UUIDField()
    transport_status = serializers.ChoiceField(choices=LabAnalyzerMessage.Status.choices, source="status")
    review_status = serializers.CharField()
    review_number = serializers.IntegerField(allow_null=True)
    imported = serializers.BooleanField()

    class Meta:
        model = LabAnalyzerMessage
        fields = ("id", "instrument_id", "profile_id", "received_at", "transport_status", "review_status",
                  "review_number", "imported")


class ReviewData(serializers.ModelSerializer):
    class Meta:
        model = LabAnalyzerReviewAttempt
        fields = ("id", "number", "status", "reason", "created_at")


class CandidateData(serializers.Serializer):
    id = serializers.UUIDField()
    parameter_id = serializers.UUIDField()
    parameter = serializers.CharField()
    unit = serializers.CharField(allow_blank=True)
    value = serializers.CharField()
    unit_id = serializers.UUIDField(allow_null=True)
    ordered_test_id = serializers.UUIDField()


class TargetInput(StrictSerializer):
    ordered_test_id = serializers.UUIDField()
    result_id = serializers.UUIDField()
    expected_revision = serializers.IntegerField(min_value=1)


class MessageDetail(MessageData):
    review = ReviewData(allow_null=True)
    blocker = serializers.CharField(allow_blank=True)
    candidates = CandidateData(many=True)
    targets = TargetInput(many=True)

    class Meta(MessageData.Meta):
        fields = MessageData.Meta.fields + ("review", "blocker", "candidates", "targets")


class ReviewInput(StrictSerializer):
    expected_review = serializers.IntegerField(min_value=0)


class ImportInput(ReviewInput):
    expected_review = serializers.IntegerField(min_value=1)
    targets = TargetInput(many=True, min_length=1, max_length=48)


class ImportedResultData(serializers.Serializer):
    result_id = serializers.UUIDField()
    revision = serializers.IntegerField()


class ImportData(serializers.Serializer):
    id = serializers.UUIDField()
    results = ImportedResultData(many=True)


def _responses_for(body, **kwargs):
    return {**_responses(body, domain="analyzer review", **kwargs),
            503: OpenApiResponse(description="Analyzer review service temporarily unavailable.")}


class InboxView(AnalyzerView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, InboxQuery], responses=_responses_for(MessageData(many=True)))
    @transaction.atomic
    def get(self, request):
        query = InboxQuery(data={name: request.query_params[name] for name in request.query_params
                                 if name not in {"page", "page_size"}})
        query.is_valid(raise_exception=True)
        scope = review.scope_for(request)
        response = self.list_data(review.inbox(scope, query.validated_data), MessageData)
        review._audit(request, scope, scope.department, "inbox_viewed")
        return response


class ReviewMessageView(AnalyzerView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses_for(MessageDetail))
    def get(self, request, message_id):
        message, latest, blocker, candidates, targets = review.detail(request, message_id)
        return Response({**MessageData(message).data, "review": ReviewData(latest).data if latest else None,
                         "blocker": blocker, "candidates": CandidateData(candidates, many=True).data, "targets": TargetInput(targets, many=True).data})


class ReviewHistoryView(AnalyzerView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses_for(ReviewData(many=True)))
    @transaction.atomic
    def get(self, request, message_id):
        scope = review.scope_for(request)
        message, _ = review._message(scope, message_id)
        response = self.list_data(message.reviews.all(), ReviewData)
        review._audit(request, scope, message, "review_history_viewed")
        return response

    @extend_schema(parameters=ORDER_CONTEXT, request=ReviewInput,
                   responses=_responses_for(ReviewData, created=True, mutation=True))
    def post(self, request, message_id):
        data = self.validate(ReviewInput)
        attempt = review.validate(request, message_id, **data)
        return Response(ReviewData(attempt).data, status=201)


class ImportView(AnalyzerView):
    @extend_schema(parameters=ORDER_CONTEXT, request=ImportInput,
                   responses=_responses_for(ImportData, created=True, mutation=True))
    def post(self, request, message_id):
        promotion, results = review.promote(request, message_id, **self.validate(ImportInput))
        return Response(ImportData({"id": promotion.pk, "results": results}).data, status=201)
