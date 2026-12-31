from django.db import DatabaseError, IntegrityError
from django.db.models import Prefetch, prefetch_related_objects
from django.http import Http404
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, NotFound, PermissionDenied
from rest_framework.generics import get_object_or_404
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.identity.access import facility_for_request

from . import order_services
from .models import LabCommandReceipt
from .specimen_selectors import ready_items
from .order_access import CLINICAL_READ, PLACE, WORKLIST_READ, authorize_order
from .selectors import effective_versions
from .order_serializers import OrderData, OrderQuery, OrderScopeQuery, OrderSummary, RequestOrderCancellation, SubmitOrder
from .serializers import RevisionInput, VersionSummary
from .views import CataloguePagination, LaboratoryAPIView, _responses

ORDER_CONTEXT = [
    OpenApiParameter("X-Facility-Code", str, OpenApiParameter.HEADER),
    OpenApiParameter("X-Department-Code", str, OpenApiParameter.HEADER, required=True),
]
ORDER_COMMAND = [
    *ORDER_CONTEXT,
    OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=True,
                     description="Stable per actor, facility, action and request body."),
]


class OrderView(LaboratoryAPIView):
    def handle_exception(self, exc):
        cause = exc.__cause__
        if isinstance(exc, DatabaseError) and (
            getattr(cause, "sqlstate", None) in {"55P03", "40P01", "40001"}
            or (isinstance(exc, IntegrityError) and getattr(getattr(cause, "diag", None), "constraint_name", None)
                in {"laboratory_laborder_accession_key", "lab_order_facility_sequence", "lab_command_idempotency"})
        ):
            exc = order_services.OrderConflict()
        denied = isinstance(exc, (AuthenticationFailed, NotAuthenticated, NotFound, Http404, PermissionDenied))
        if denied or isinstance(exc, order_services.OrderConflict):
            request = self.request
            actor = request.user if request.successful_authenticator else None
            event = "authorization_denied" if denied else "integrity_conflict"
            record_security_event(
                request=request, actor=actor, facility=facility_for_request(request) if actor else None,
                action=f"laboratory.order.{event}", resource_type="api",
                resource_id=request.resolver_match.url_name, result="failure", metadata={"method": request.method},
            )
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response

    def order_data(self, order):
        lines = ready_items()
        prefetch_related_objects([order], Prefetch("items", queryset=lines))
        return OrderData(order).data

    def order_query(self, request, serializer):
        query = serializer(data={key: request.query_params[key] for key in serializer().fields
                                 if key in request.query_params})
        query.is_valid(raise_exception=True)
        filters = dict(query.validated_data)
        permission = CLINICAL_READ if filters.pop("scope") == "clinical" else WORKLIST_READ
        if "encounter_id" in filters:
            filters["encounter_id"] = filters.pop("encounter_id")
        return authorize_order(request, permission).orders().filter(**filters)


class OrderableTestsView(OrderView):
    @extend_schema(parameters=[*ORDER_CONTEXT, OpenApiParameter("code", str, OpenApiParameter.QUERY)],
                   responses=_responses(VersionSummary(many=True), domain="order"))
    def get(self, request):
        scope = authorize_order(request, PLACE)
        rows = effective_versions(scope.facility).select_related("test").order_by("test__code", "-number")
        if "code" in request.query_params:
            rows = rows.filter(test__code=request.query_params["code"])
        return self.list_data(rows, VersionSummary)


class OrderCollectionView(OrderView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, OrderQuery], responses=_responses(OrderSummary(many=True), domain="order"))
    def get(self, request):
        return self.list_data(self.order_query(request, OrderQuery), OrderSummary)

    @extend_schema(parameters=ORDER_COMMAND, request=SubmitOrder,
                   responses={**_responses(OrderData, created=True, mutation=True, domain="order"), 200: OrderData})
    def post(self, request):
        order, created = order_services.submit(request, self.validate(SubmitOrder))
        return Response(self.order_data(order), status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class OrderDetailView(OrderView):
    @extend_schema(parameters=[*ORDER_CONTEXT, OrderScopeQuery], responses=_responses(OrderData, domain="order"))
    def get(self, request, order_id):
        scope = self.order_query(request, OrderScopeQuery)
        order = get_object_or_404(scope, pk=order_id)
        return Response(self.order_data(order))


class CancellationRequestView(OrderView):
    @extend_schema(parameters=ORDER_COMMAND, request=RequestOrderCancellation, responses=_responses(OrderData, mutation=True, domain="order"))
    def post(self, request, order_id):
        row = order_services.cancellation(request, order_id, LabCommandReceipt.Command.REQUEST_CANCELLATION,
                                          self.validate(RequestOrderCancellation))
        return Response(self.order_data(row))


class EarlyCancellationView(OrderView):
    @extend_schema(parameters=ORDER_COMMAND, request=RevisionInput, responses=_responses(OrderData, mutation=True, domain="order"))
    def post(self, request, order_id):
        row = order_services.cancellation(request, order_id, LabCommandReceipt.Command.CANCEL,
                                          self.validate(RevisionInput))
        return Response(self.order_data(row))
