from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module, require_permission

from .edge import (
    export_downtime_snapshot,
    ingest_edge_batch,
    record_heartbeat,
    register_edge_node,
    render_zpl_template,
    review_downtime_back_entry,
    submit_downtime_back_entry,
)
from .models import DowntimeBackEntry, DowntimeSnapshot, EdgeNode, EdgeQueueItem, ZplTemplate
from .serializers import (
    DowntimeBackEntryCreateResponseSerializer,
    DowntimeBackEntryCreateSerializer,
    DowntimeBackEntryReviewSerializer,
    DowntimeBackEntrySerializer,
    DowntimeSnapshotRequestSerializer,
    DowntimeSnapshotSerializer,
    EdgeBatchIngestResponseSerializer,
    EdgeBatchIngestSerializer,
    EdgeHeartbeatSerializer,
    EdgeNodeCreateSerializer,
    EdgeNodeSerializer,
    EdgeQueueItemSerializer,
    ZplRenderRequestSerializer,
    ZplRenderResponseSerializer,
    ZplTemplateCreateSerializer,
    ZplTemplateSerializer,
)

EDGE_READ = [require_module("edge"), require_permission("edge.read")]
EDGE_WRITE = [require_module("edge"), require_permission("edge.write")]
EDGE_RECONCILE = [require_module("edge"), require_permission("edge.reconcile")]


def _facility(request):
    facility = facility_for_request(request)
    if facility is None:
        raise PermissionDenied("Select a facility you are authorized to access.")
    return facility


def _require_extra(request, permission_code: str):
    if not require_permission(permission_code)().has_permission(request, None):
        raise PermissionDenied("You do not have permission to perform this action.")


@extend_schema(methods=["GET"], responses=EdgeNodeSerializer(many=True))
@extend_schema(methods=["POST"], request=EdgeNodeCreateSerializer, responses=EdgeNodeSerializer)
@api_view(["GET", "POST"])
@permission_classes(EDGE_READ)
def edge_nodes(request):
    facility = _facility(request)
    if request.method == "GET":
        return Response(EdgeNodeSerializer(EdgeNode.objects.filter(facility=facility), many=True).data)
    _require_extra(request, "edge.configure")
    ser = EdgeNodeCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        node = register_edge_node(
            facility=facility,
            actor=request.user,
            request=request,
            **ser.validated_data,
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    except IntegrityError:
        return Response({"detail": "That edge node code already exists at this facility."}, status=status.HTTP_400_BAD_REQUEST)
    return Response(EdgeNodeSerializer(node).data, status=status.HTTP_201_CREATED)


@extend_schema(request=EdgeHeartbeatSerializer, responses=EdgeNodeSerializer)
@api_view(["POST"])
@permission_classes(EDGE_WRITE)
def edge_heartbeat(request):
    facility = _facility(request)
    ser = EdgeHeartbeatSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        node = record_heartbeat(
            facility=facility,
            actor=request.user,
            request=request,
            **ser.validated_data,
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(EdgeNodeSerializer(node).data)


@extend_schema(methods=["GET"], responses=ZplTemplateSerializer(many=True))
@extend_schema(methods=["POST"], request=ZplTemplateCreateSerializer, responses=ZplTemplateSerializer)
@api_view(["GET", "POST"])
@permission_classes(EDGE_READ)
def zpl_templates(request):
    facility = _facility(request)
    if request.method == "GET":
        return Response(ZplTemplateSerializer(ZplTemplate.objects.filter(facility=facility), many=True).data)
    _require_extra(request, "edge.configure")
    ser = ZplTemplateCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        tpl = ZplTemplate.objects.create(
            tenant=facility.tenant,
            facility=facility,
            code=ser.validated_data["code"].strip().upper(),
            name=ser.validated_data["name"].strip(),
            kind=ser.validated_data["kind"],
            template_body=ser.validated_data["template_body"],
            is_active=ser.validated_data["is_active"],
        )
    except IntegrityError:
        return Response({"detail": "That template code already exists at this facility."}, status=status.HTTP_400_BAD_REQUEST)
    return Response(ZplTemplateSerializer(tpl).data, status=status.HTTP_201_CREATED)


@extend_schema(request=ZplRenderRequestSerializer, responses=ZplRenderResponseSerializer)
@api_view(["POST"])
@permission_classes(EDGE_WRITE)
def zpl_template_render(request, template_id):
    facility = _facility(request)
    ser = ZplRenderRequestSerializer(data=request.data or {})
    ser.is_valid(raise_exception=True)
    try:
        result = render_zpl_template(
            facility=facility, template_id=template_id, context=ser.validated_data["context"]
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(result)


@extend_schema(responses=EdgeQueueItemSerializer(many=True))
@api_view(["GET"])
@permission_classes(EDGE_READ)
def edge_queue(request):
    facility = _facility(request)
    rows = EdgeQueueItem.objects.filter(facility=facility).select_related("edge_node")[:100]
    return Response(EdgeQueueItemSerializer(rows, many=True).data)


@extend_schema(request=EdgeBatchIngestSerializer, responses=EdgeBatchIngestResponseSerializer)
@api_view(["POST"])
@permission_classes(EDGE_WRITE)
def edge_queue_ingest(request):
    facility = _facility(request)
    ser = EdgeBatchIngestSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        item, duplicate = ingest_edge_batch(
            facility=facility,
            actor=request.user,
            request=request,
            **ser.validated_data,
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(
        {"duplicate": duplicate, "item": EdgeQueueItemSerializer(item).data},
        status=status.HTTP_200_OK if duplicate else status.HTTP_201_CREATED,
    )


@extend_schema(methods=["GET"], responses=DowntimeSnapshotSerializer(many=True))
@extend_schema(methods=["POST"], request=DowntimeSnapshotRequestSerializer, responses=DowntimeSnapshotSerializer)
@api_view(["GET", "POST"])
@permission_classes(EDGE_READ)
def downtime_snapshots(request):
    facility = _facility(request)
    if request.method == "GET":
        rows = DowntimeSnapshot.objects.filter(facility=facility).select_related("edge_node")[:50]
        return Response(DowntimeSnapshotSerializer(rows, many=True).data)
    _require_extra(request, "edge.write")
    ser = DowntimeSnapshotRequestSerializer(data=request.data or {})
    ser.is_valid(raise_exception=True)
    try:
        snap = export_downtime_snapshot(
            facility=facility,
            node_code=ser.validated_data["node_code"],
            actor=request.user,
            request=request,
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(DowntimeSnapshotSerializer(snap).data, status=status.HTTP_201_CREATED)


@extend_schema(methods=["GET"], responses=DowntimeBackEntrySerializer(many=True))
@extend_schema(
    methods=["POST"],
    request=DowntimeBackEntryCreateSerializer,
    responses=DowntimeBackEntryCreateResponseSerializer,
)
@api_view(["GET", "POST"])
@permission_classes(EDGE_READ)
def downtime_back_entries(request):
    facility = _facility(request)
    if request.method == "GET":
        rows = DowntimeBackEntry.objects.filter(facility=facility).select_related("patient", "edge_node")[:100]
        return Response(DowntimeBackEntrySerializer(rows, many=True).data)
    _require_extra(request, "edge.write")
    ser = DowntimeBackEntryCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        row, duplicate = submit_downtime_back_entry(
            facility=facility,
            actor=request.user,
            request=request,
            **ser.validated_data,
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(
        {"duplicate": duplicate, "entry": DowntimeBackEntrySerializer(row).data},
        status=status.HTTP_200_OK if duplicate else status.HTTP_201_CREATED,
    )


@extend_schema(request=DowntimeBackEntryReviewSerializer, responses=DowntimeBackEntrySerializer)
@api_view(["POST"])
@permission_classes(EDGE_RECONCILE)
def downtime_back_entry_review(request, entry_id):
    facility = _facility(request)
    ser = DowntimeBackEntryReviewSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        row = review_downtime_back_entry(
            facility=facility,
            entry_id=entry_id,
            decision=ser.validated_data["decision"],
            review_note=ser.validated_data["review_note"],
            actor=request.user,
            request=request,
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(DowntimeBackEntrySerializer(row).data)
