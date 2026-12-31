from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module, require_permission

from .models import OutboxEvent, WebhookSubscription
from .outbox import create_subscription, relay_outbox_events, replay_outbox_event
from .serializers import (
    OutboxEventSerializer,
    OutboxRelayRequestSerializer,
    OutboxRelayResponseSerializer,
    OutboxReplayResponseSerializer,
    WebhookSubscriptionCreateSerializer,
    WebhookSubscriptionSerializer,
)

OUTBOX_READ = [require_module("outbox"), require_permission("outbox.read")]
OUTBOX_WRITE = [require_module("outbox"), require_permission("outbox.write")]
OUTBOX_REPLAY = [require_module("outbox"), require_permission("outbox.replay")]
OUTBOX_CONFIGURE = [require_module("outbox"), require_permission("outbox.configure")]


def _facility(request):
    facility = facility_for_request(request)
    if facility is None:
        raise PermissionDenied("Select a facility you are authorized to access.")
    return facility


def _require_extra(request, permission_code: str):
    if not require_permission(permission_code)().has_permission(request, None):
        raise PermissionDenied("You do not have permission to perform this action.")


@extend_schema(responses=OutboxEventSerializer(many=True))
@api_view(["GET"])
@permission_classes(OUTBOX_READ)
def outbox_events(request):
    facility = _facility(request)
    qs = OutboxEvent.objects.filter(facility=facility).prefetch_related("delivery_logs")
    event_status = (request.GET.get("status") or "").strip()
    if event_status:
        qs = qs.filter(status=event_status)
    event_type = (request.GET.get("event_type") or "").strip()
    if event_type:
        qs = qs.filter(event_type=event_type)
    return Response(OutboxEventSerializer(qs[:100], many=True).data)


@extend_schema(request=None, responses=OutboxReplayResponseSerializer)
@api_view(["POST"])
@permission_classes(OUTBOX_REPLAY)
def outbox_event_replay(request, event_id):
    facility = _facility(request)
    get_object_or_404(OutboxEvent, pk=event_id, facility=facility)
    try:
        event, requeued = replay_outbox_event(
            facility=facility, event_id=event_id, actor=request.user, request=request
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response({"requeued": requeued, "event": OutboxEventSerializer(event).data})


@extend_schema(request=OutboxRelayRequestSerializer, responses=OutboxRelayResponseSerializer)
@api_view(["POST"])
@permission_classes(OUTBOX_WRITE)
def outbox_relay(request):
    facility = _facility(request)
    ser = OutboxRelayRequestSerializer(data=request.data or {})
    ser.is_valid(raise_exception=True)
    summary = relay_outbox_events(facility=facility, limit=ser.validated_data["limit"])
    return Response(summary)


@extend_schema(methods=["GET"], responses=WebhookSubscriptionSerializer(many=True))
@extend_schema(
    methods=["POST"],
    request=WebhookSubscriptionCreateSerializer,
    responses=WebhookSubscriptionSerializer,
)
@api_view(["GET", "POST"])
@permission_classes(OUTBOX_READ)
def outbox_subscriptions(request):
    facility = _facility(request)
    if request.method == "GET":
        rows = WebhookSubscription.objects.filter(facility=facility)
        return Response(WebhookSubscriptionSerializer(rows, many=True).data)
    _require_extra(request, "outbox.configure")
    ser = WebhookSubscriptionCreateSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        sub = create_subscription(
            facility=facility,
            actor=request.user,
            request=request,
            **ser.validated_data,
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    except IntegrityError:
        return Response(
            {"detail": "A webhook subscription with this name already exists at this facility."},
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(WebhookSubscriptionSerializer(sub).data, status=status.HTTP_201_CREATED)
