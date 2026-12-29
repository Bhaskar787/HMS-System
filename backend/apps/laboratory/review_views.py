from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from . import review_selectors, review_services
from .models import LabReviewDecision
from .order_access import WORKLIST_READ, authorize_order
from .order_views import ORDER_CONTEXT
from .result_views import BenchView
from .review_serializers import (
    AuthorizationPreviewData, AuthorizeReviewInput, ReturnReviewInput, ReviewDecisionData, ReviewQueueData,
    ReviewQueueQuery, ReviewVersionInput,
)
from .views import CataloguePagination, _responses

REVIEW_COMMAND = [
    *ORDER_CONTEXT, OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=True),
]


class ReviewView(BenchView):
    audit_namespace = "review"
    conflict_event = "decision_rejected"


class ReviewWorklistView(ReviewView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, ReviewQueueQuery], responses=_responses(ReviewQueueData(many=True), domain="review"))
    def get(self, request):
        scopes = review_selectors.review_scopes(request)
        if not scopes:
            raise PermissionDenied("An eligible professional review grant is required.")
        query = ReviewQueueQuery(data={key: request.query_params[key] for key in request.query_params
                                       if key not in {"page", "page_size"}})
        query.is_valid(raise_exception=True)
        rows = review_selectors.review_queue(next(iter(scopes.values())), query.validated_data)
        pager = CataloguePagination()
        page = pager.paginate_queryset(review_selectors.review_facts(rows, request.user.pk), request, view=self)
        context = {"actor_id": request.user.pk, "review_permissions": scopes}
        return pager.get_paginated_response(ReviewQueueData(page, many=True, context=context).data)


class ReviewHistoryView(ReviewView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses(ReviewDecisionData(many=True), domain="review"))
    def get(self, request, result_id):
        scope = authorize_order(request, WORKLIST_READ, bench=True)
        result = get_object_or_404(review_selectors.scoped_results(scope), pk=result_id)
        return self.list_data(result.review_decisions.all(), ReviewDecisionData)


class VerifyResultView(ReviewView):
    @extend_schema(parameters=REVIEW_COMMAND, request=ReviewVersionInput,
                   responses=_responses(ReviewDecisionData, mutation=True, domain="review"))
    def post(self, request, result_id):
        response = review_services.decide(request, result_id, LabReviewDecision.Action.VERIFY,
                                          **self.validate(ReviewVersionInput))
        return Response(ReviewDecisionData(response).data)


class AuthorizeResultView(ReviewView):
    @extend_schema(parameters=REVIEW_COMMAND, request=AuthorizeReviewInput,
                   responses=_responses(ReviewDecisionData, mutation=True, domain="review"))
    def post(self, request, result_id):
        data = self.validate(AuthorizeReviewInput)
        data.pop("confirmed")
        response = review_services.decide(request, result_id, LabReviewDecision.Action.AUTHORIZE, **data)
        return Response(ReviewDecisionData(response).data)


class AuthorizePreviewView(ReviewView):
    @extend_schema(parameters=ORDER_CONTEXT, request=ReviewVersionInput,
                   responses=_responses(AuthorizationPreviewData, mutation=True, domain="review"))
    def post(self, request, result_id):
        preview = review_services.preview_authorization(request, result_id, **self.validate(ReviewVersionInput))
        return Response(AuthorizationPreviewData(preview).data)


class ReturnResultView(ReviewView):
    @extend_schema(parameters=REVIEW_COMMAND, request=ReturnReviewInput,
                   responses=_responses(ReviewDecisionData, mutation=True, domain="review"))
    def post(self, request, result_id):
        response = review_services.decide(request, result_id, LabReviewDecision.Action.RETURN,
                                          **self.validate(ReturnReviewInput))
        return Response(ReviewDecisionData(response).data)
