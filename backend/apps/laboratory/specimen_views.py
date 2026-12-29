from django.db import DatabaseError
from django.http import Http404
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, NotFound, PermissionDenied
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.identity.access import facility_for_request

from . import specimen_disposition, specimen_services
from .models import LabCommandReceipt, LabSpecimen
from .order_access import COLLECT, SPECIMEN_DISPOSITION, authorize_order
from .order_services import OrderConflict
from .order_views import ORDER_COMMAND, ORDER_CONTEXT
from .serializers import RevisionInput
from .specimen_selectors import collection_tasks, scannable_specimens, visible_specimens
from .specimen_serializers import (
    BarcodeLookupInput, CollectionData, CollectionQuery, CollectionTaskData, CollectInput,
    LabelCommandData, ReceivingQuery, ReprintInput, SpecimenData, SpecimenEventData, SpecimenInvalidateInput, SpecimenRejectInput,
)
from .views import CataloguePagination, LaboratoryAPIView, _responses


class SpecimenView(LaboratoryAPIView):
    def handle_exception(self, exc):
        if isinstance(exc, DatabaseError) and getattr(exc.__cause__, "sqlstate", None) in {"55P03", "40P01", "40001"}:
            exc = OrderConflict("The collection or label task changed. Reload and try again.")
        denied = isinstance(exc, (AuthenticationFailed, NotAuthenticated, NotFound, Http404, PermissionDenied))
        if denied or isinstance(exc, OrderConflict):
            request = self.request
            actor = request.user if request.successful_authenticator else None
            event = "authorization_denied" if denied else "integrity_conflict"
            record_security_event(
                request=request, actor=actor, facility=facility_for_request(request) if actor else None,
                action=f"laboratory.specimen.{event}", result="failure", resource_type="api",
                resource_id=request.resolver_match.url_name, metadata={"method": request.method},
            )
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


class CollectionTasksView(SpecimenView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, CollectionQuery],
                   responses=_responses(CollectionTaskData(many=True), domain="specimen"))
    def get(self, request):
        scope = authorize_order(request, COLLECT)
        query = CollectionQuery(data={key: request.query_params[key] for key in ("order_id",) if key in request.query_params})
        query.is_valid(raise_exception=True)
        tasks = collection_tasks(scope)
        if "order_id" in query.validated_data:
            tasks = tasks.filter(pk=query.validated_data["order_id"])
        return self.list_data(tasks, CollectionTaskData)


class CollectSpecimenView(SpecimenView):
    @extend_schema(parameters=ORDER_COMMAND, request=CollectInput,
                   responses={**_responses(CollectionData, created=True, mutation=True, domain="specimen"),
                              200: CollectionData})
    def post(self, request, order_id):
        specimen, event, created = specimen_services.collect(request, order_id, self.validate(CollectInput))
        return Response(CollectionData({"specimen": specimen, "event": event}).data,
                        status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


class BarcodeLookupView(SpecimenView):
    @extend_schema(parameters=ORDER_CONTEXT, request=BarcodeLookupInput,
                   responses=_responses(SpecimenData, domain="specimen"))
    def post(self, request):
        data = self.validate(BarcodeLookupInput)
        receiving = data["scope"] == "receiving"
        scope = authorize_order(request, SPECIMEN_DISPOSITION if receiving else COLLECT)
        specimen = get_object_or_404(scannable_specimens(scope), barcode=data["barcode"])
        return Response(SpecimenData(specimen, context={"receiving": receiving}).data)


class LabelIssueView(SpecimenView):
    @extend_schema(parameters=ORDER_COMMAND, request=RevisionInput,
                   responses=_responses(LabelCommandData, mutation=True, domain="specimen"))
    def post(self, request, specimen_id):
        specimen, event = specimen_services.issue_label(request, specimen_id, LabCommandReceipt.Command.LABEL,
                                                         self.validate(RevisionInput))
        return Response(LabelCommandData({"specimen": specimen, "event": event}).data)


class LabelReprintView(SpecimenView):
    @extend_schema(parameters=ORDER_COMMAND, request=ReprintInput,
                   responses=_responses(LabelCommandData, mutation=True, domain="specimen"))
    def post(self, request, specimen_id):
        specimen, event = specimen_services.issue_label(request, specimen_id, LabCommandReceipt.Command.REPRINT,
                                                         self.validate(ReprintInput))
        return Response(LabelCommandData({"specimen": specimen, "event": event}).data)


class ReceivingWorklistView(SpecimenView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, ReceivingQuery],
                   responses=_responses(SpecimenData(many=True), domain="specimen"))
    def get(self, request):
        scope = authorize_order(request, SPECIMEN_DISPOSITION)
        query = ReceivingQuery(data={key: request.query_params[key] for key in ("status",) if key in request.query_params})
        query.is_valid(raise_exception=True)
        states = ([query.validated_data["status"]] if "status" in query.validated_data else
                  [LabSpecimen.Status.COLLECTED, LabSpecimen.Status.RECEIVED])
        rows = visible_specimens(scope).filter(status__in=states)
        pager = CataloguePagination()
        page = pager.paginate_queryset(rows, request, view=self)
        return pager.get_paginated_response(SpecimenData(page, many=True, context={"receiving": True}).data)


class SpecimenHistoryView(SpecimenView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses(SpecimenEventData(many=True), domain="specimen"))
    def get(self, request, specimen_id):
        scope = authorize_order(request, SPECIMEN_DISPOSITION)
        specimen = get_object_or_404(visible_specimens(scope), pk=specimen_id)
        return self.list_data(specimen.events.all(), SpecimenEventData)


class DispositionCommandView(SpecimenView):
    command = None
    input_serializer = RevisionInput

    @extend_schema(parameters=ORDER_COMMAND, request=RevisionInput,
                   responses=_responses(CollectionData, mutation=True, domain="specimen"))
    def post(self, request, specimen_id):
        specimen, event = specimen_disposition.disposition(
            request, specimen_id, self.command, self.validate(self.input_serializer),
        )
        return Response(CollectionData({"specimen": specimen, "event": event}, context={"receiving": True}).data)


class RejectSpecimenView(DispositionCommandView):
    command = LabCommandReceipt.Command.REJECT
    input_serializer = SpecimenRejectInput

    @extend_schema(parameters=ORDER_COMMAND, request=SpecimenRejectInput,
                   responses=_responses(CollectionData, mutation=True, domain="specimen"))
    def post(self, request, specimen_id):
        return super().post(request, specimen_id)


class InvalidateSpecimenView(DispositionCommandView):
    command = LabCommandReceipt.Command.INVALIDATE
    input_serializer = SpecimenInvalidateInput

    @extend_schema(parameters=ORDER_COMMAND, request=SpecimenInvalidateInput,
                   responses=_responses(CollectionData, mutation=True, domain="specimen"))
    def post(self, request, specimen_id):
        return super().post(request, specimen_id)
