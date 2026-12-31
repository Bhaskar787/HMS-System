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

from . import builder, selectors, serializers as s, services
from .models import (
    Dhis2FacilityConfig,
    HmisExport,
    HmisIndicatorMapping,
    ReportDigestRun,
    ReportDigestSchedule,
    SavedReportTemplate,
)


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


class CustomBuilderCatalogView(ReportsView):
    @extend_schema(responses=OpenApiTypes.OBJECT)
    def get(self, request):
        return Response({"sources": builder.catalog_payload()})


class CustomBuilderRunView(ReportsView):
    access = {"POST": ("reports.read", "reports.export")}

    def perform_content_negotiation(self, request, force=False):
        return (self.get_renderers()[0], self.get_renderers()[0].media_type)

    @extend_schema(
        request=s.CustomReportRunInputSerializer,
        parameters=[OpenApiParameter("format", OpenApiTypes.STR, required=False, enum=["json", "csv"])],
        responses={200: s.CustomReportResultSerializer},
    )
    def post(self, request):
        data = self.valid(s.CustomReportRunInputSerializer)
        result = builder.run_custom_report(
            facility=self.facility,
            data_source=data["data_source"],
            columns=data.get("columns") or [],
            filters=data.get("filters") or {},
            sort_by=data.get("sort_by") or "",
            sort_dir=data.get("sort_dir") or "asc",
            visible_patient_ids=self.visible_patient_ids(),
        )
        fmt = request.query_params.get("format", "json").lower()
        if fmt == "csv":
            csv_text = builder.custom_report_to_csv(result)
            resp = HttpResponse(csv_text, content_type="text/csv; charset=utf-8")
            resp["Content-Disposition"] = f'attachment; filename="custom-{data["data_source"]}.csv"'
            return resp
        return Response(result)


class SavedReportTemplateListView(ReportsView):
    access = {"GET": ("reports.read",), "POST": ("reports.read", "reports.configure")}

    @extend_schema(responses=s.SavedReportTemplateSerializer(many=True))
    def get(self, request):
        rows = SavedReportTemplate.objects.filter(facility=self.facility)
        return Response(s.SavedReportTemplateSerializer(rows, many=True).data)

    @extend_schema(request=s.SavedReportTemplateSerializer, responses={201: s.SavedReportTemplateSerializer})
    def post(self, request):
        data = self.valid(s.SavedReportTemplateSerializer)
        row = builder.save_report_template(
            facility=self.facility,
            user=request.user,
            name=data["name"],
            data_source=data["data_source"],
            columns=data.get("columns_json", []),
            filters=data.get("filters_json", {}),
            sort_by=data.get("sort_by", ""),
            sort_dir=data.get("sort_dir", "asc"),
            is_shared=data.get("is_shared", True),
            request=request,
        )
        return Response(s.SavedReportTemplateSerializer(row).data, status=status.HTTP_201_CREATED)


class SavedReportTemplateDetailView(ReportsView):
    access = {"GET": ("reports.read",), "DELETE": ("reports.read", "reports.configure")}
    http_method_names = ["get", "delete", "options"]

    @extend_schema(responses=s.SavedReportTemplateSerializer)
    def get(self, request, pk):
        row = SavedReportTemplate.objects.filter(pk=pk, facility=self.facility).first()
        if row is None:
            raise NotFound("Saved report template not found.")
        return Response(s.SavedReportTemplateSerializer(row).data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        row = SavedReportTemplate.objects.filter(pk=pk, facility=self.facility).first()
        if row is None:
            raise NotFound("Saved report template not found.")
        row.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReportDigestListView(ReportsView):
    access = {"GET": ("reports.read", "reports.configure"), "POST": ("reports.configure",)}

    @extend_schema(responses=s.ReportDigestScheduleSerializer(many=True))
    def get(self, request):
        rows = ReportDigestSchedule.objects.filter(facility=self.facility)
        return Response(s.ReportDigestScheduleSerializer(rows, many=True).data)

    @extend_schema(request=s.ReportDigestScheduleSerializer, responses={201: s.ReportDigestScheduleSerializer})
    def post(self, request):
        data = self.valid(s.ReportDigestScheduleSerializer)
        row = builder.save_digest_schedule(
            facility=self.facility,
            user=request.user,
            name=data["name"],
            template_id=data.get("template_id"),
            report_key=data.get("report_key", ""),
            frequency=data["frequency"],
            send_hour_nepal=data["send_hour_nepal"],
            recipients=data["recipients_json"],
            is_active=data.get("is_active", True),
            request=request,
        )
        return Response(s.ReportDigestScheduleSerializer(row).data, status=status.HTTP_201_CREATED)


class ReportDigestDetailView(ReportsView):
    access = {"PATCH": ("reports.configure",), "DELETE": ("reports.configure",)}
    http_method_names = ["patch", "delete", "options"]

    @extend_schema(request=s.ReportDigestScheduleSerializer, responses=s.ReportDigestScheduleSerializer)
    def patch(self, request, pk):
        existing = ReportDigestSchedule.objects.filter(pk=pk, facility=self.facility).first()
        if existing is None:
            raise NotFound("Report digest schedule not found.")
        merged = {
            "name": request.data.get("name", existing.name),
            "template_id": request.data.get("template_id", existing.template_id),
            "report_key": request.data.get("report_key", existing.report_key),
            "frequency": request.data.get("frequency", existing.frequency),
            "send_hour_nepal": request.data.get("send_hour_nepal", existing.send_hour_nepal),
            "recipients": request.data.get("recipients", existing.recipients_json),
            "is_active": request.data.get("is_active", existing.is_active),
        }
        ser = s.ReportDigestScheduleSerializer(data=merged)
        ser.is_valid(raise_exception=True)
        data = ser.validated_data
        row = builder.save_digest_schedule(
            schedule_id=pk,
            facility=self.facility,
            user=request.user,
            name=data["name"],
            template_id=data.get("template_id"),
            report_key=data.get("report_key", ""),
            frequency=data["frequency"],
            send_hour_nepal=data["send_hour_nepal"],
            recipients=data["recipients_json"],
            is_active=data.get("is_active", True),
            request=request,
        )
        return Response(s.ReportDigestScheduleSerializer(row).data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        row = ReportDigestSchedule.objects.filter(pk=pk, facility=self.facility).first()
        if row is None:
            raise NotFound("Report digest schedule not found.")
        row.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)


class ReportDigestSendNowView(ReportsView):
    access = {"POST": ("reports.configure", "reports.export")}

    @extend_schema(request=None, responses=s.ReportDigestRunSerializer)
    def post(self, request, pk):
        row = builder.send_digest(facility=self.facility, schedule_id=pk, actor=request.user, request=request)
        return Response(s.ReportDigestRunSerializer(row).data)


class ReportDigestRunListView(ReportsView):
    access = {"GET": ("reports.read", "reports.configure")}

    @extend_schema(responses=s.ReportDigestRunSerializer(many=True))
    def get(self, request):
        rows = ReportDigestRun.objects.filter(facility=self.facility).select_related("schedule")[:50]
        return Response(s.ReportDigestRunSerializer(rows, many=True).data)
