"""Synthetic analyzer management and isolated machine receipt endpoints."""
from django.db import DatabaseError, transaction
from django.db.models import Q
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.extensions import OpenApiAuthenticationExtension
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework.exceptions import (
    APIException, AuthenticationFailed, NotAuthenticated, NotFound, ParseError, PermissionDenied, UnsupportedMediaType,
)
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.core.audit import record_security_event

from . import analyzer_access as access, analyzer_services as services
from .analyzer_serializers import (
    CredentialData, EmptyInput, InstrumentData, InstrumentDetail, InstrumentInput, InstrumentQuery, ProfileData, ProfileInput,
    ReceiptData, RotationData, RotationInput, SyntheticWireInput,
)
from .analyzer_transport import (
    MAX_BYTES, AnalyzerAuthentication, AnalyzerDeviceThrottle, AnalyzerIPThrottle, PayloadTooLarge, read_payload,
)
from .order_services import OrderConflict
from .order_views import ORDER_CONTEXT
from .views import CataloguePagination, LaboratoryAPIView, _responses


class AnalyzerAuthenticationSchema(OpenApiAuthenticationExtension):
    target_class = AnalyzerAuthentication
    name = "syntheticAnalyzerCredential"

    def get_security_definition(self, auto_schema):
        return {"type": "apiKey", "in": "header", "name": "Authorization",
                "description": "Dedicated credential in the form Analyzer <opaque-key>.<secret>."}


def _metadata_scope(request, *, query_fields=()):
    try:
        return access.staff_scope(request, access.CONFIGURE, query_fields=query_fields)
    except PermissionDenied:
        return access.staff_scope(request, access.APPROVE, query_fields=query_fields)


class AnalyzerUnavailable(APIException):
    status_code = 503
    default_detail = "Analyzer service is temporarily unavailable."
    default_code = "analyzer_unavailable"


class AnalyzerView(LaboratoryAPIView):
    def handle_exception(self, exc):
        sqlstate = getattr(exc.__cause__, "sqlstate", None)
        if isinstance(exc, DatabaseError) and sqlstate in {"55P03", "40P01", "40001"}:
            exc = OrderConflict("The analyzer state changed. Retry with current metadata.")
        if isinstance(exc, (AuthenticationFailed, NotAuthenticated, PermissionDenied, NotFound, Http404,
                            PayloadTooLarge, ParseError, UnsupportedMediaType)):
            try:
                record_security_event(
                    request=self.request, action="analyzers.request_denied", result="failure", resource_type="api",
                    metadata={"operation": self.request.resolver_match.url_name},
                )
            except DatabaseError:
                exc = AnalyzerUnavailable()
        if not isinstance(exc, (APIException, Http404, DjangoPermissionDenied)):
            exc = AnalyzerUnavailable()
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        result = super().finalize_response(request, response, *args, **kwargs)
        result["Cache-Control"] = "private, no-store"
        result["X-Content-Type-Options"] = "nosniff"
        return result


class InstrumentsView(AnalyzerView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, InstrumentQuery],
                   responses=_responses(InstrumentData(many=True), domain="analyzer"))
    @transaction.atomic
    def get(self, request):
        scope = _metadata_scope(request, query_fields=("q", "status"))
        query = InstrumentQuery(data={name: request.query_params[name] for name in ("q", "status")
                                      if name in request.query_params})
        query.is_valid(raise_exception=True)
        rows = services.instruments(scope)
        if term := query.validated_data.get("q"):
            rows = rows.filter(Q(code__icontains=term) | Q(name__icontains=term))
        if state := query.validated_data.get("status"):
            rows = rows.filter(status=state)
        return self.list_data(rows, InstrumentData)

    @extend_schema(parameters=ORDER_CONTEXT, request=InstrumentInput,
                   responses=_responses(InstrumentData, created=True, mutation=True, domain="analyzer"))
    def post(self, request):
        return Response(InstrumentData(services.register(request, **self.validate(InstrumentInput))).data, status=201)


class InstrumentView(AnalyzerView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses(InstrumentDetail, domain="analyzer"))
    @transaction.atomic
    def get(self, request, instrument_id):
        scope = _metadata_scope(request)
        row = get_object_or_404(services.instruments(scope), pk=instrument_id)
        row.latest_credential = services.latest_credential(row)
        return Response(InstrumentDetail(row).data)


class ProfilesView(AnalyzerView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses(ProfileData(many=True), domain="analyzer"))
    @transaction.atomic
    def get(self, request, instrument_id):
        scope = _metadata_scope(request)
        device = get_object_or_404(services.instruments(scope), pk=instrument_id)
        return self.list_data(device.profiles.select_related("approval").prefetch_related("mappings__parameter"), ProfileData)

    @extend_schema(parameters=ORDER_CONTEXT, request=ProfileInput,
                   responses=_responses(ProfileData, created=True, mutation=True, domain="analyzer"))
    def post(self, request, instrument_id):
        row = services.create_profile(request, instrument_id, **self.validate(ProfileInput))
        return Response(ProfileData(row).data, status=201)


class ActivateView(AnalyzerView):
    @extend_schema(parameters=ORDER_CONTEXT, request=EmptyInput,
                   responses=_responses(ProfileData, mutation=True, domain="analyzer"))
    def post(self, request, instrument_id, profile_id):
        self.validate(EmptyInput)
        return Response(ProfileData(services.activate(request, instrument_id, profile_id)).data)


class SuspendView(AnalyzerView):
    @extend_schema(parameters=ORDER_CONTEXT, request=EmptyInput,
                   responses=_responses(InstrumentData, mutation=True, domain="analyzer"))
    def post(self, request, instrument_id):
        self.validate(EmptyInput)
        return Response(InstrumentData(services.suspend(request, instrument_id)).data)


class RotateView(AnalyzerView):
    @extend_schema(parameters=ORDER_CONTEXT, request=RotationInput,
                   responses=_responses(RotationData, created=True, mutation=True, domain="analyzer"))
    def post(self, request, instrument_id):
        row, authorization = services.rotate(request, instrument_id, **self.validate(RotationInput))
        return Response({**CredentialData(row).data, "authorization": authorization}, status=201)


class RevokeView(AnalyzerView):
    @extend_schema(parameters=ORDER_CONTEXT, request=EmptyInput,
                   responses=_responses(CredentialData, mutation=True, domain="analyzer"))
    def post(self, request, instrument_id, credential_id):
        self.validate(EmptyInput)
        return Response(CredentialData(services.revoke(request, instrument_id, credential_id)).data)


class IntakeView(AnalyzerView):
    authentication_classes = [AnalyzerAuthentication]
    permission_classes = [IsAuthenticated]
    throttle_classes = [AnalyzerDeviceThrottle]

    def perform_authentication(self, request):
        throttle = AnalyzerIPThrottle()
        if not throttle.allow_request(request, self):
            self.throttled(request, throttle.wait())
        super().perform_authentication(request)

    @extend_schema(
        request={"application/json": SyntheticWireInput},
        responses={
            200: ReceiptData, 202: ReceiptData, 400: OpenApiResponse(description="Invalid HTTP body framing."),
            401: OpenApiResponse(description="Missing or revoked machine credential."),
            403: OpenApiResponse(description="Analyzer intake or device scope unavailable."),
            409: ReceiptData, 413: OpenApiResponse(description="Payload exceeds the configured byte limit."),
            415: OpenApiResponse(description="Expected application/json."),
            429: OpenApiResponse(description="Intake rate exceeded."),
            503: OpenApiResponse(description="Receipt could not be confirmed. Retry with the same bytes and external identifier."),
        },
    )
    def post(self, request):
        data = read_payload(request, MAX_BYTES)
        row, replayed = services.intake(request, data, timezone.now())
        status = 409 if row.reason == "identifier_conflict" else 200 if replayed else 202
        return Response(ReceiptData({"pk": row.pk, "status": row.status, "reason": row.reason,
                                     "received_at": row.received_at, "replayed": replayed}).data, status=status)
