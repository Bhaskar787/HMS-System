"""Patient-only, non-cacheable laboratory report endpoints."""
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import DatabaseError, transaction
from django.http import Http404, HttpResponse
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import serializers
from rest_framework.exceptions import APIException, AuthenticationFailed, NotAuthenticated, NotFound, PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import record_security_event
from apps.laboratory.serializers import StrictSerializer

from . import lab_reports
from .access import PortalUnavailable
from .permissions import IsPatientAccount
from .throttling import PortalPatientIPThrottle, PortalPatientThrottle


class PortalLabReportQuery(StrictSerializer):
    q = serializers.CharField(max_length=64, required=False)
    category = serializers.CharField(max_length=120, required=False)
    issued_from = serializers.DateField(required=False)
    issued_through = serializers.DateField(required=False)
    page = serializers.IntegerField(min_value=1, required=False)

    def validate(self, attrs):
        if {"issued_from", "issued_through"} <= attrs.keys() and attrs["issued_from"] > attrs["issued_through"]:
            raise serializers.ValidationError("Select a valid report date range.")
        return attrs


class PortalLabReportSummary(serializers.Serializer):
    id = serializers.UUIDField()
    version = serializers.IntegerField()
    report_number = serializers.CharField()
    accession = serializers.CharField()
    issued_at = serializers.DateTimeField()
    facility = serializers.CharField()
    department = serializers.CharField()
    categories = serializers.ListField(child=serializers.CharField())
    synthetic = serializers.BooleanField()


class PortalLabReportPage(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = PortalLabReportSummary(many=True)
    categories = serializers.ListField(child=serializers.CharField())


class PortalReportReference(serializers.Serializer):
    lower = serializers.CharField(allow_null=True)
    upper = serializers.CharField(allow_null=True)
    lower_inclusive = serializers.BooleanField()
    upper_inclusive = serializers.BooleanField()
    codes = serializers.ListField(child=serializers.CharField())


class PortalReportObservation(serializers.Serializer):
    parameter = serializers.CharField()
    type = serializers.CharField()
    value = serializers.CharField()
    unit = serializers.CharField()
    flag = serializers.CharField()
    reference = PortalReportReference(allow_null=True)


class PortalReportSpecimen(serializers.Serializer):
    type = serializers.CharField()
    collected = serializers.DateTimeField(allow_null=True)
    received = serializers.DateTimeField(allow_null=True)


class PortalReportTest(serializers.Serializer):
    name = serializers.CharField()
    category = serializers.CharField()
    panel = serializers.CharField(allow_null=True)
    specimens = PortalReportSpecimen(many=True)
    observations = PortalReportObservation(many=True)


class PortalLabReportDetail(PortalLabReportSummary):
    tests = PortalReportTest(many=True)


ERRORS = {
    400: OpenApiResponse(description="Invalid report filters."),
    401: OpenApiResponse(description="Current patient session required."),
    403: OpenApiResponse(description="Portal access is unavailable for this account."),
    404: OpenApiResponse(description="Report unavailable."),
    429: OpenApiResponse(description="Request limit exceeded."),
    503: OpenApiResponse(description="Report service unavailable."),
}


class PortalLabReportView(APIView):
    permission_classes = [IsAuthenticated, IsPatientAccount]
    throttle_classes = [PortalPatientThrottle, PortalPatientIPThrottle]

    def handle_exception(self, exc):
        if isinstance(exc, (AuthenticationFailed, NotAuthenticated, PermissionDenied, DjangoPermissionDenied,
                            NotFound, Http404, PortalUnavailable)):
            request = self.request
            account = getattr(request, "_patient_account", None)
            record_security_event(
                request=request, actor=account.user if account else None,
                facility=account.patient.registered_facility if account else None,
                action="portal.lab_report.access_denied", result="failure", resource_type="api",
                metadata={"operation": request.resolver_match.url_name},
            )
        if isinstance(exc, (Http404, NotFound)):
            exc = NotFound("Report unavailable.")
        if isinstance(exc, DatabaseError) or not isinstance(exc, (APIException, Http404, DjangoPermissionDenied)):
            exc = PortalUnavailable()
        return super().handle_exception(exc)

    def finalize_response(self, request, response, *args, **kwargs):
        result = super().finalize_response(request, response, *args, **kwargs)
        result["Cache-Control"] = "private, no-store"
        result["Referrer-Policy"] = "no-referrer"
        result["X-Content-Type-Options"] = "nosniff"
        return result

    def audit(self, facility, account, action, version=None):
        record_security_event(
            request=self.request, actor=account.user, facility=facility,
            action=f"portal.lab_report.{action}", result="success", resource_type="laboratory.labreportversion",
            resource_id=version.pk if version else None,
        )

    def scope(self):
        facility, account, provenance = lab_reports.locked_scope(self.request)
        return facility, account, lab_reports.visible_versions(facility, account, provenance)

    def no_queries(self):
        if self.request.query_params:
            raise serializers.ValidationError("Unexpected report parameters.")


class PortalReportPagination(PageNumberPagination):
    page_size = 10


class PortalLabReportsView(PortalLabReportView):
    @extend_schema(operation_id="portal_lab_reports_list", parameters=[PortalLabReportQuery], responses={200: PortalLabReportPage, **ERRORS})
    @transaction.atomic
    def get(self, request):
        facility, account, rows = self.scope()
        query = PortalLabReportQuery(data={key: request.query_params[key] for key in request.query_params})
        query.is_valid(raise_exception=True)
        pager = PortalReportPagination()
        page = pager.paginate_queryset(lab_reports.report_list(rows, query.validated_data), request)
        response = pager.get_paginated_response(PortalLabReportSummary(
            [lab_reports.summary(row) for row in page], many=True,
        ).data)
        response.data["categories"] = lab_reports.categories_for(rows)
        self.audit(facility, account, "list_viewed")
        return response


class PortalLabReportDetailView(PortalLabReportView):
    @extend_schema(responses={200: PortalLabReportDetail, **ERRORS})
    @transaction.atomic
    def get(self, request, version_id):
        self.no_queries()
        facility, account, rows = self.scope()
        row, _ = lab_reports.verified_artifact(rows, version_id)
        data = PortalLabReportDetail(lab_reports.detail(row)).data
        self.audit(facility, account, "viewed", row)
        return Response(data)


class PortalLabReportPdfView(PortalLabReportView):
    @extend_schema(responses={(200, "application/pdf"): OpenApiTypes.BINARY, **ERRORS})
    @transaction.atomic
    def get(self, request, version_id):
        self.no_queries()
        facility, account, rows = self.scope()
        row, data = lab_reports.verified_artifact(rows, version_id)
        self.audit(facility, account, "pdf_accessed", row)
        response = HttpResponse(data, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{row.report.number}-v{row.number}.pdf"'
        return response
