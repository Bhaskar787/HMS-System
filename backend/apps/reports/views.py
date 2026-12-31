from datetime import date

from django.core.exceptions import ObjectDoesNotExist
from django.http import HttpResponse
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.response import Response

from apps.emergency.views import EmergencyView, _any_of
from apps.identity.permissions import require_module
from apps.patients.selectors import authorized_patients

from . import selectors, serializers as s, services
from .models import Dhis2FacilityConfig, HmisExport, HmisIndicatorMapping


def _parse_date(raw: str | None, default: date, label: str) -> date:
    if not raw:
        return default
    try:
        return date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError({label: "Enter a valid YYYY-MM-DD date."}) from exc


def _date_range(request) -> tuple[date, date]:
    today = timezone.localdate()
    start = _parse_date(request.query_params.get("date_from"), today, "date_from")
    end = _parse_date(request.query_params.get("date_to"), today, "date_to")
    if end < start:
        raise ValidationError({"date_to": "End date cannot be before start date."})
    return start, end


class ReportsView(EmergencyView):
    default_access: tuple = ("reports.read",)

    def codes(self):
        return self.access.get(self.request.method) or self.default_access

    def get_permissions(self):
        return [require_module("reports")(), _any_of(*self.codes())()]

    def handle_exception(self, exc):
        if isinstance(exc, services.ReportsError):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, ObjectDoesNotExist):
            exc = NotFound("Not found.")
        return super().handle_exception(exc)

    def visible_patient_ids(self):
        return authorized_patients(self.request, self.facility, self.codes()).values_list("pk", flat=True)


class CensusReportView(ReportsView):
    @extend_schema(
        parameters=[
            OpenApiParameter("date_from", OpenApiTypes.DATE, required=False),
            OpenApiParameter("date_to", OpenApiTypes.DATE, required=False),
        ],
        responses=s.CensusReportSerializer,
    )
    def get(self, request):
        start, end = _date_range(request)
        return Response(selectors.daily_census(self.facility, start, end))


class CollectionsReportView(ReportsView):
    @extend_schema(
        parameters=[
            OpenApiParameter("date_from", OpenApiTypes.DATE, required=False),
            OpenApiParameter("date_to", OpenApiTypes.DATE, required=False),
        ],
        responses=s.CollectionsReportSerializer,
    )
    def get(self, request):
        start, end = _date_range(request)
        return Response(selectors.collections_summary(self.facility, start, end))


class UnbilledReportView(ReportsView):
    @extend_schema(
        parameters=[OpenApiParameter("older_than_hours", OpenApiTypes.INT, required=False)],
        responses=s.UnbilledReportSerializer,
    )
    def get(self, request):
        raw_hours = request.query_params.get("older_than_hours", "0")
        try:
            hours = int(raw_hours)
        except ValueError as exc:
            raise ValidationError({"older_than_hours": "Enter a whole number of hours."}) from exc
        if hours < 0:
            raise ValidationError({"older_than_hours": "Hours cannot be negative."})
        data = selectors.unbilled_services_audit(
            self.facility,
            older_than_hours=hours,
            visible_patient_ids=self.visible_patient_ids(),
        )
        return Response(data)


class DiagnosticsReportView(ReportsView):
    @extend_schema(
        parameters=[
            OpenApiParameter("date_from", OpenApiTypes.DATE, required=False),
            OpenApiParameter("date_to", OpenApiTypes.DATE, required=False),
        ],
        responses=s.DiagnosticsReportSerializer,
    )
    def get(self, request):
        start = _parse_date(request.query_params.get("date_from"), None, "date_from") if request.query_params.get("date_from") else None
        end = _parse_date(request.query_params.get("date_to"), None, "date_to") if request.query_params.get("date_to") else None
        if start and end and end < start:
            raise ValidationError({"date_to": "End date cannot be before start date."})
        return Response(
            selectors.pending_diagnostics(
                self.facility,
                start_date=start,
                end_date=end,
                visible_patient_ids=self.visible_patient_ids(),
            )
        )


class StockAlertsReportView(ReportsView):
    @extend_schema(responses=s.StockAlertsReportSerializer)
    def get(self, request):
        return Response(selectors.stock_alerts(self.facility))


class HmisConfigView(ReportsView):
    access = {"GET": ("reports.read", "reports.configure", "reports.export"), "PUT": ("reports.configure",)}

    def _current(self):
        cfg = Dhis2FacilityConfig.objects.filter(facility=self.facility).first()
        return {
            "configured": cfg is not None,
            "config": s.Dhis2FacilityConfigSerializer(cfg).data if cfg else None,
            "available_metrics": [
                {"key": key, "label": label} for key, label in HmisIndicatorMapping.MetricKey.choices
            ],
        }

    @extend_schema(responses=s.HmisConfigEnvelopeSerializer)
    def get(self, request):
        return Response(self._current())

    @extend_schema(request=s.Dhis2FacilityConfigSerializer, responses=s.HmisConfigEnvelopeSerializer)
    def put(self, request):
        data = self.valid(s.Dhis2FacilityConfigSerializer)
        services.save_dhis2_config(**data, **self.scope())
        return Response(self._current())


class HmisMappingListView(ReportsView):
    access = {"GET": ("reports.read", "reports.configure", "reports.export"), "POST": ("reports.configure",)}

    @extend_schema(responses=s.HmisIndicatorMappingSerializer(many=True))
    def get(self, request):
        rows = HmisIndicatorMapping.objects.filter(facility=self.facility).order_by("indicator_key")
        return Response(s.HmisIndicatorMappingSerializer(rows, many=True).data)

    @extend_schema(request=s.HmisIndicatorMappingSerializer, responses={201: s.HmisIndicatorMappingSerializer})
    def post(self, request):
        data = self.valid(s.HmisIndicatorMappingSerializer)
        row = services.save_indicator_mapping(**data, **self.scope())
        return Response(s.HmisIndicatorMappingSerializer(row).data, status=status.HTTP_201_CREATED)


class HmisMappingDetailView(ReportsView):
    access = {"PATCH": ("reports.configure",)}
    http_method_names = ["patch", "options"]

    @extend_schema(request=s.HmisIndicatorMappingUpdateSerializer, responses=s.HmisIndicatorMappingSerializer)
    def patch(self, request, pk):
        data = self.valid(s.HmisIndicatorMappingUpdateSerializer)
        row = services.save_indicator_mapping(
            mapping_id=pk,
            indicator_key="",
            **data,
            **self.scope(),
        )
        return Response(s.HmisIndicatorMappingSerializer(row).data)


class HmisExportListView(ReportsView):
    access = {"GET": ("reports.read", "reports.export"), "POST": ("reports.export",)}

    @extend_schema(responses=s.HmisExportSerializer(many=True))
    def get(self, request):
        rows = HmisExport.objects.filter(facility=self.facility).select_related("created_by__staff_profile")
        return Response(s.HmisExportSerializer(rows, many=True).data)

    @extend_schema(request=s.HmisExportCreateSerializer, responses={201: s.HmisExportSerializer})
    def post(self, request):
        data = self.valid(s.HmisExportCreateSerializer)
        row = services.generate_hmis_export(**data, **self.scope())
        return Response(s.HmisExportSerializer(row).data, status=status.HTTP_201_CREATED)


class HmisExportDetailView(ReportsView):
    access = {"GET": ("reports.read", "reports.export")}

    @extend_schema(responses=s.HmisExportSerializer)
    def get(self, request, pk):
        row = HmisExport.objects.filter(pk=pk, facility=self.facility).select_related("created_by__staff_profile").first()
        if row is None:
            raise NotFound("HMIS export not found.")
        return Response(s.HmisExportSerializer(row).data)


class HmisExportDownloadView(ReportsView):
    access = {"GET": ("reports.export",)}

    def perform_content_negotiation(self, request, force=False):
        return (self.get_renderers()[0], self.get_renderers()[0].media_type)

    @extend_schema(
        parameters=[OpenApiParameter("format", OpenApiTypes.STR, required=False, enum=["csv", "json"])],
        responses={200: OpenApiTypes.BINARY},
    )
    def get(self, request, pk):
        row = HmisExport.objects.filter(pk=pk, facility=self.facility).first()
        if row is None:
            raise NotFound("HMIS export not found.")
        fmt = request.query_params.get("format", "json").lower()
        if fmt == "csv":
            csv_text = services.export_to_csv(row)
            resp = HttpResponse(csv_text, content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = f'attachment; filename="{row.export_number.replace("/", "-")}.csv"'
            return resp
        if fmt == "json":
            return Response(row.payload_json)
        raise ValidationError({"format": "Select json or csv."})
