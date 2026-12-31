from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import record_security_event
from apps.emergency.views import _any_of
from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module

from . import selectors, serializers as s, services
from .models import ImagingProcedure, Modality, PacsConfig, PacsStudyLink, ReportTemplate

CREATED = status.HTTP_201_CREATED


class RadiologyView(APIView):
    modules: tuple[str, ...] = ("radiology",)
    access: dict[str, tuple[str, ...]] = {}
    default_access: tuple[str, ...] = ("radiology.read",)

    def get_permissions(self):
        codes = self.access.get(self.request.method) or self.default_access
        return [*(require_module(m)() for m in self.modules), _any_of(*codes)()]

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.facility = facility_for_request(request)
        if self.facility is None:
            raise PermissionDenied("Select a facility you are authorized to access.")

    def handle_exception(self, exc):
        if isinstance(exc, services.RadiologyConflict):
            return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
        if isinstance(exc, services.RadiologyError):
            return Response({"detail": str(exc)}, status=status.HTTP_400_BAD_REQUEST)
        if isinstance(exc, DjangoValidationError):
            return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
        return super().handle_exception(exc)

    def valid(self, serializer_class):
        payload = serializer_class(data=self.request.data)
        payload.is_valid(raise_exception=True)
        return payload.validated_data

    def order_for(self, order_id):
        row = selectors.visible_orders(self.request, self.facility).filter(pk=order_id).first()
        if row is None:
            raise NotFound("Imaging order not found.")
        return row


class ModalityListView(RadiologyView):
    access = {
        "GET": ("radiology.read", "radiology.order", "radiology.perform", "radiology.configure"),
        "POST": ("radiology.configure", "radiology.write"),
    }

    @extend_schema(responses=s.ModalitySerializer(many=True))
    def get(self, request):
        rows = Modality.objects.filter(facility=self.facility)
        return Response(s.ModalitySerializer(rows, many=True).data)

    @extend_schema(request=s.ModalityInputSerializer, responses={201: s.ModalitySerializer})
    def post(self, request):
        row = services.save_modality(facility=self.facility, **self.valid(s.ModalityInputSerializer))
        return Response(s.ModalitySerializer(row).data, status=CREATED)


class ProcedureListView(RadiologyView):
    access = {
        "GET": ("radiology.read", "radiology.order", "radiology.perform", "radiology.configure"),
        "POST": ("radiology.configure", "radiology.write"),
    }

    @extend_schema(responses=s.ImagingProcedureSerializer(many=True))
    def get(self, request):
        rows = ImagingProcedure.objects.filter(facility=self.facility).select_related("modality")
        return Response(s.ImagingProcedureSerializer(rows, many=True).data)

    @extend_schema(request=s.ImagingProcedureInputSerializer, responses={201: s.ImagingProcedureSerializer})
    def post(self, request):
        row = services.save_procedure(facility=self.facility, **self.valid(s.ImagingProcedureInputSerializer))
        return Response(s.ImagingProcedureSerializer(row).data, status=CREATED)


class TemplateListView(RadiologyView):
    access = {
        "GET": ("radiology.read", "radiology.perform", "radiology.approve", "radiology.configure"),
        "POST": ("radiology.configure", "radiology.write"),
    }

    @extend_schema(responses=s.ReportTemplateSerializer(many=True))
    def get(self, request):
        rows = ReportTemplate.objects.filter(facility=self.facility)
        return Response(s.ReportTemplateSerializer(rows, many=True).data)

    @extend_schema(request=s.ReportTemplateInputSerializer, responses={201: s.ReportTemplateSerializer})
    def post(self, request):
        row = services.save_template(facility=self.facility, **self.valid(s.ReportTemplateInputSerializer))
        return Response(s.ReportTemplateSerializer(row).data, status=CREATED)


class OrderListView(RadiologyView):
    access = {
        "GET": ("radiology.read", "radiology.order", "radiology.perform", "radiology.approve"),
        "POST": ("radiology.order", "radiology.write"),
    }

    @extend_schema(
        parameters=[
            OpenApiParameter("status", str, required=False),
            OpenApiParameter("modality_code", str, required=False),
            OpenApiParameter("patient_id", str, required=False),
        ],
        responses=s.ImagingOrderSerializer(many=True),
    )
    def get(self, request):
        qs = selectors.visible_orders(request, self.facility)
        if status_param := request.query_params.get("status"):
            qs = qs.filter(status=status_param)
        if modality_code := request.query_params.get("modality_code"):
            qs = qs.filter(modality__code=modality_code)
        if patient_id := request.query_params.get("patient_id"):
            qs = qs.filter(patient_id=patient_id)
        return Response(s.ImagingOrderSerializer(qs[:100], many=True).data)

    @extend_schema(request=s.PlaceOrderInputSerializer, responses={201: s.ImagingOrderSerializer})
    def post(self, request):
        order = services.place_imaging_order(
            facility=self.facility, actor=request.user, request=request, **self.valid(s.PlaceOrderInputSerializer)
        )
        return Response(s.ImagingOrderSerializer(self.order_for(order.pk)).data, status=CREATED)


class OrderDetailView(RadiologyView):
    access = {"GET": ("radiology.read", "radiology.order", "radiology.perform", "radiology.approve")}

    @extend_schema(responses=s.ImagingOrderSerializer)
    def get(self, request, order_id):
        order = self.order_for(order_id)
        record_security_event(
            request=request,
            actor=request.user,
            facility=self.facility,
            action="radiology.order.viewed",
            result="success",
            resource_type="imaging_order",
            resource_id=order.pk,
        )
        return Response(s.ImagingOrderSerializer(order).data)


class OrderScheduleView(RadiologyView):
    access = {"POST": ("radiology.perform", "radiology.write")}

    @extend_schema(request=s.ScheduleOrderInputSerializer, responses=s.ImagingOrderSerializer)
    def post(self, request, order_id):
        self.order_for(order_id)
        services.schedule_imaging_order(
            facility=self.facility, order_id=order_id, actor=request.user, request=request,
            **self.valid(s.ScheduleOrderInputSerializer),
        )
        return Response(s.ImagingOrderSerializer(self.order_for(order_id)).data)


class OrderCancelView(RadiologyView):
    access = {"POST": ("radiology.order", "radiology.perform", "radiology.write")}

    @extend_schema(request=s.CancelOrderInputSerializer, responses=s.ImagingOrderSerializer)
    def post(self, request, order_id):
        self.order_for(order_id)
        services.cancel_imaging_order(
            facility=self.facility, order_id=order_id, actor=request.user, request=request,
            **self.valid(s.CancelOrderInputSerializer),
        )
        return Response(s.ImagingOrderSerializer(self.order_for(order_id)).data)


class ModalityWorklistView(RadiologyView):
    access = {"GET": ("radiology.perform", "radiology.write", "radiology.read")}

    @extend_schema(
        parameters=[
            OpenApiParameter("modality_code", str, required=False),
            OpenApiParameter("ae_title", str, required=False),
        ],
        responses=s.MwlItemSerializer(many=True),
    )
    def get(self, request):
        rows = selectors.modality_worklist(
            self.facility,
            modality_code=(request.query_params.get("modality_code") or "").strip(),
            ae_title=(request.query_params.get("ae_title") or "").strip(),
        )
        return Response(s.MwlItemSerializer(rows, many=True).data)


class MppsUpdateView(RadiologyView):
    access = {"POST": ("radiology.perform", "radiology.write")}

    @extend_schema(request=s.MppsInputSerializer, responses=s.ImagingOrderSerializer)
    def post(self, request, order_id):
        self.order_for(order_id)
        data = self.valid(s.MppsInputSerializer)
        services.update_mpps(
            facility=self.facility,
            order_id=order_id,
            mpps_status=data["mpps_status"],
            study_instance_uid=data.get("study_instance_uid") or "",
            dose_data=data.get("dose"),
            actor=request.user,
            request=request,
        )
        return Response(s.ImagingOrderSerializer(self.order_for(order_id)).data)


class DoseLogCreateView(RadiologyView):
    access = {"POST": ("radiology.perform", "radiology.write")}

    @extend_schema(request=s.DoseLogInputSerializer, responses={201: s.DoseLogSerializer})
    def post(self, request, order_id):
        self.order_for(order_id)
        row = services.log_dose(
            facility=self.facility, order_id=order_id, actor=request.user, request=request,
            **self.valid(s.DoseLogInputSerializer),
        )
        return Response(s.DoseLogSerializer(row).data, status=CREATED)


class ReportDraftView(RadiologyView):
    access = {"PUT": ("radiology.perform", "radiology.write", "radiology.approve")}

    @extend_schema(request=s.ReportDraftInputSerializer, responses=s.ImagingOrderSerializer)
    def put(self, request, order_id):
        self.order_for(order_id)
        services.save_report_draft(
            facility=self.facility, order_id=order_id, actor=request.user, request=request,
            **self.valid(s.ReportDraftInputSerializer),
        )
        return Response(s.ImagingOrderSerializer(self.order_for(order_id)).data)


class ReportAuthoriseView(RadiologyView):
    access = {"POST": ("radiology.approve",)}

    @extend_schema(request=None, responses=s.ImagingOrderSerializer)
    def post(self, request, order_id):
        self.order_for(order_id)
        services.authorise_report(facility=self.facility, order_id=order_id, actor=request.user, request=request)
        return Response(s.ImagingOrderSerializer(self.order_for(order_id)).data)


class ReportAddendumView(RadiologyView):
    access = {"POST": ("radiology.approve",)}

    @extend_schema(request=s.RadiologyAddendumInputSerializer, responses={201: s.ImagingOrderSerializer})
    def post(self, request, order_id):
        self.order_for(order_id)
        services.add_report_addendum(
            facility=self.facility, order_id=order_id, actor=request.user, request=request,
            **self.valid(s.RadiologyAddendumInputSerializer),
        )
        return Response(s.ImagingOrderSerializer(self.order_for(order_id)).data, status=CREATED)


class PacsConfigView(RadiologyView):
    modules = ("radiology", "pacs")
    access = {
        "GET": ("pacs.read", "pacs.write", "pacs.configure"),
        "PUT": ("pacs.configure",),
    }

    @extend_schema(responses=s.PacsConfigSerializer)
    def get(self, request):
        cfg = PacsConfig.objects.filter(facility=self.facility).first()
        if not cfg:
            return Response({"viewer_url_template": "", "ae_title": "", "dicomweb_base_url": "", "is_active": False})
        return Response(s.PacsConfigSerializer(cfg).data)

    @extend_schema(request=s.PacsConfigSerializer, responses=s.PacsConfigSerializer)
    def put(self, request):
        cfg = services.save_pacs_config(facility=self.facility, **self.valid(s.PacsConfigSerializer))
        return Response(s.PacsConfigSerializer(cfg).data)


class PacsStudyLinkListView(RadiologyView):
    modules = ("radiology", "pacs")
    access = {
        "GET": ("pacs.read", "pacs.write"),
        "POST": ("pacs.write",),
    }

    @extend_schema(
        parameters=[OpenApiParameter("order_id", str, required=False)],
        responses=s.PacsStudyLinkSerializer(many=True),
    )
    def get(self, request):
        qs = PacsStudyLink.objects.filter(facility=self.facility).select_related("order", "facility")
        if order_id := request.query_params.get("order_id"):
            qs = qs.filter(order_id=order_id)
        return Response(s.PacsStudyLinkSerializer(qs[:100], many=True).data)

    @extend_schema(request=s.PacsStudyLinkInputSerializer, responses={201: s.PacsStudyLinkSerializer})
    def post(self, request):
        data = self.valid(s.PacsStudyLinkInputSerializer)
        self.order_for(data["order_id"])
        link = services.link_pacs_study(facility=self.facility, actor=request.user, request=request, **data)
        return Response(s.PacsStudyLinkSerializer(link).data, status=CREATED)
