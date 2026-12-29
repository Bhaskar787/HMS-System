from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.response import Response

from . import critical_selectors, critical_services
from .critical_serializers import (
    CriticalCommandInput, CriticalCommunicateInput, CriticalCreatedData, CriticalHistoryData, CriticalNotificationData,
    CriticalQuery,
)
from .models import LabCriticalEvent
from .order_views import ORDER_CONTEXT
from .result_views import BenchView
from .review_serializers import ReviewVersionInput
from .views import CataloguePagination, _responses

AUDIENCE = OpenApiParameter("audience", str, enum=["laboratory", "recipient"])
COMMAND = [*ORDER_CONTEXT, OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=True)]


class CriticalView(BenchView):
    audit_namespace = "critical"
    conflict_event = "command_rejected"

    def visible(self, request):
        scope, inbox = critical_selectors.read_scope(request)
        return critical_selectors.visible(scope, inbox), inbox


class CriticalListView(CriticalView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, CriticalQuery],
                   responses=_responses(CriticalNotificationData(many=True), domain="critical"))
    def get(self, request):
        rows, inbox = self.visible(request)
        query = CriticalQuery(data={
            key: request.query_params[key] for key in request.query_params if key not in {"page", "page_size"}
        })
        query.is_valid(raise_exception=True)
        rows = critical_selectors.worklist(critical_selectors.notification_state(rows), query.validated_data)
        pager = CataloguePagination()
        page = pager.paginate_queryset(rows, request, view=self)
        return pager.get_paginated_response(CriticalNotificationData(page, many=True, context={"inbox": inbox}).data)


class CriticalDetailView(CriticalView):
    @extend_schema(parameters=[*ORDER_CONTEXT, AUDIENCE], responses=_responses(CriticalNotificationData, domain="critical"))
    def get(self, request, notification_id):
        rows, inbox = self.visible(request)
        row = get_object_or_404(critical_selectors.notification_state(rows), pk=notification_id)
        return Response(CriticalNotificationData(row, context={"inbox": inbox}).data)


class CriticalHistoryView(CriticalView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, AUDIENCE],
                   responses=_responses(CriticalHistoryData(many=True), domain="critical"))
    def get(self, request, notification_id):
        rows, inbox = self.visible(request)
        notification = get_object_or_404(rows, pk=notification_id)
        history = notification.events.all()
        if inbox:
            delivered = history.get(kind=LabCriticalEvent.Kind.COMMUNICATED)
            history = history.filter(sequence__gte=delivered.sequence)
        return self.list_data(history, CriticalHistoryData)


class CriticalCommunicateView(CriticalView):
    @extend_schema(parameters=COMMAND, request=CriticalCommunicateInput,
                   responses=_responses(CriticalHistoryData, mutation=True, domain="critical"))
    def post(self, request, notification_id):
        event = critical_services.communicate(request, notification_id, **self.validate(CriticalCommunicateInput))
        return Response(CriticalHistoryData(event).data)


class CriticalAcknowledgeView(CriticalView):
    @extend_schema(parameters=COMMAND, request=CriticalCommandInput,
                   responses=_responses(CriticalHistoryData, mutation=True, domain="critical"))
    def post(self, request, notification_id):
        event = critical_services.acknowledge(request, notification_id, **self.validate(CriticalCommandInput))
        return Response(CriticalHistoryData(event).data)


class CriticalAssessmentView(CriticalView):
    @extend_schema(parameters=ORDER_CONTEXT, request=ReviewVersionInput,
                   responses=_responses(CriticalCreatedData, mutation=True, domain="critical"))
    def post(self, request, result_id):
        result = critical_services.assess_legacy_result(request, result_id, **self.validate(ReviewVersionInput))
        return Response(CriticalCreatedData(result).data)
