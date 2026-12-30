from django.db import DatabaseError
from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, NotFound, PermissionDenied
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.identity.access import facility_for_request

from . import result_selectors, result_services, review_selectors
from .models import LabResultSet
from .order_access import WORKLIST_READ, authorize_order
from .order_services import OrderConflict
from .order_views import ORDER_CONTEXT
from .result_serializers import BenchAssignmentInput, BenchDetailData, BenchItemData, EditResultInput, ResultData, WorklistQuery
from .serializers import RevisionInput
from .views import CataloguePagination, LaboratoryAPIView, _responses


class BenchView(LaboratoryAPIView):
    audit_namespace = "result"
    conflict_event = "integrity_conflict"

    def handle_exception(self, exc):
        if isinstance(exc, DatabaseError) and getattr(exc.__cause__, "sqlstate", None) in {"55P03", "40P01", "40001"}:
            exc = OrderConflict("The bench workflow changed. Reload and try again.")
        denied = isinstance(exc, (AuthenticationFailed, NotAuthenticated, NotFound, Http404, PermissionDenied))
        if denied or isinstance(exc, OrderConflict):
            request = self.request
            actor = request.user if request.successful_authenticator else None
            event = "authorization_denied" if denied else self.conflict_event
            record_security_event(
                request=request, actor=actor, facility=facility_for_request(request) if actor else None,
                action=f"laboratory.{self.audit_namespace}.{event}", result="failure", resource_type="api",
                resource_id=request.resolver_match.url_name, metadata={"method": request.method},
            )
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response

    def item_data(self, request, item_id):
        scope = authorize_order(request, WORKLIST_READ, bench=True)
        rows = result_selectors.details(result_selectors.worklist(scope, {"item_id": item_id}))
        return BenchDetailData(get_object_or_404(rows)).data

    def result_rows(self, rows):
        return result_selectors.result_history(review_selectors.review_facts(rows, self.request.user.pk))

    def result_context(self):
        return {"actor_id": self.request.user.pk, "review_permissions": review_selectors.review_scopes(self.request)}

    def result_data(self, result):
        return ResultData(self.result_rows(LabResultSet.objects.filter(pk=result.pk)).get(),
                          context=self.result_context()).data


class WorklistView(BenchView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, WorklistQuery], responses=_responses(BenchItemData(many=True), domain="worklist"))
    def get(self, request):
        scope = authorize_order(request, WORKLIST_READ, bench=True)
        query = WorklistQuery(data={key: request.query_params[key] for key in request.query_params
                                    if key not in {"page", "page_size"}})
        query.is_valid(raise_exception=True)
        return self.list_data(result_selectors.worklist(scope, query.validated_data), BenchItemData)


class BenchItemView(BenchView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses(BenchDetailData, domain="worklist"))
    def get(self, request, item_id):
        return Response(self.item_data(request, item_id))


class ItemResultsView(BenchView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses(ResultData(many=True), domain="result"))
    def get(self, request, item_id):
        scope = authorize_order(request, WORKLIST_READ, bench=True)
        item = get_object_or_404(result_selectors.bench_items(scope), pk=item_id)
        pager = CataloguePagination()
        page = pager.paginate_queryset(self.result_rows(item.result_sets.all()), request, view=self)
        return pager.get_paginated_response(ResultData(page, many=True, context=self.result_context()).data)

    @extend_schema(parameters=ORDER_CONTEXT, request=RevisionInput,
                   responses=_responses(ResultData, created=True, mutation=True, domain="result"))
    def post(self, request, item_id):
        result = result_services.create_result(request, item_id, **self.validate(RevisionInput))
        return Response(self.result_data(result), status=status.HTTP_201_CREATED)


class ClaimView(BenchView):
    @extend_schema(parameters=ORDER_CONTEXT, request=RevisionInput,
                   responses=_responses(BenchDetailData, mutation=True, domain="worklist"))
    def post(self, request, item_id):
        result_services.assign_work(request, item_id, **self.validate(RevisionInput))
        return Response(self.item_data(request, item_id))


class ReassignView(BenchView):
    @extend_schema(parameters=ORDER_CONTEXT, request=BenchAssignmentInput,
                   responses=_responses(BenchDetailData, mutation=True, domain="worklist"))
    def post(self, request, item_id):
        result_services.assign_work(request, item_id, **self.validate(BenchAssignmentInput))
        return Response(self.item_data(request, item_id))


class EditResultView(BenchView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses(ResultData, domain="result"))
    def get(self, request, result_id):
        scope = authorize_order(request, WORKLIST_READ, bench=True)
        rows = self.result_rows(review_selectors.scoped_results(scope))
        return Response(ResultData(get_object_or_404(rows, pk=result_id), context=self.result_context()).data)

    @extend_schema(parameters=ORDER_CONTEXT, request=EditResultInput,
                   responses=_responses(ResultData, mutation=True, domain="result"))
    def patch(self, request, result_id):
        data = self.validate(EditResultInput)
        result = result_services.edit_result(request, result_id, data["expected_revision"], data["observations"])
        return Response(self.result_data(result))


class SubmitResultView(BenchView):
    @extend_schema(parameters=ORDER_CONTEXT, request=RevisionInput,
                   responses=_responses(ResultData, mutation=True, domain="result"))
    def post(self, request, result_id):
        result = result_services.submit_result(request, result_id, **self.validate(RevisionInput))
        return Response(self.result_data(result))
