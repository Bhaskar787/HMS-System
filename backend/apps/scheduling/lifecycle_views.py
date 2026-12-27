"""Explicit scoped schedule and slot lifecycle API."""
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.pagination import LimitOffsetPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from . import lifecycle_services as lifecycle
from .models import Appointment, DoctorSchedule, Slot
from .selectors import available_slots


class ScheduleLifecycleInput(serializers.Serializer):
    confirmation = serializers.CharField(max_length=128, write_only=True)
    reason = serializers.ChoiceField(choices=lifecycle.REASONS)
    confirmed = serializers.BooleanField()


class ScheduleLifecyclePreview(serializers.Serializer):
    resource_id = serializers.IntegerField()
    practitioner = serializers.CharField()
    department = serializers.CharField()
    current_state = serializers.CharField()
    proposed_state = serializers.CharField()
    dependencies = serializers.ListField(child=serializers.CharField())
    blockers = serializers.ListField(child=serializers.CharField())
    confirmation = serializers.CharField(allow_null=True)


class ScheduleLifecycleResult(serializers.Serializer):
    id = serializers.IntegerField()
    state = serializers.CharField()


def _handle(request, kind, pk, action):
    if request.method == "GET":
        response = Response(lifecycle.preview(request, kind, pk, action))
        response["Cache-Control"] = "no-store"
        return response
    data = ScheduleLifecycleInput(data=request.data)
    data.is_valid(raise_exception=True)
    return Response(lifecycle.apply(request, kind, pk, action, **data.validated_data))


@extend_schema(methods=["GET"], responses=ScheduleLifecyclePreview)
@extend_schema(methods=["POST"], request=ScheduleLifecycleInput, responses=ScheduleLifecycleResult)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def schedule_lifecycle(request, pk, action):
    return _handle(request, "schedule", pk, action)


@extend_schema(methods=["GET"], responses=ScheduleLifecyclePreview)
@extend_schema(methods=["POST"], request=ScheduleLifecycleInput, responses=ScheduleLifecycleResult)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def slot_lifecycle(request, pk, action):
    return _handle(request, "slot", pk, action)


class ManagedSlot(serializers.ModelSerializer):
    practitioner_name = serializers.CharField()
    available = serializers.BooleanField(read_only=True)
    lifecycle_actions = serializers.ListField(child=serializers.CharField(), read_only=True)

    class Meta:
        model = Slot
        fields = ("id", "schedule_id", "practitioner_name", "start_at", "end_at", "is_blocked",
                  "available", "lifecycle_actions")


class SlotPage(LimitOffsetPagination):
    default_limit = 50
    max_limit = 200


class ManagedSlotPage(serializers.Serializer):
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)
    results = ManagedSlot(many=True)


@extend_schema(responses=ManagedSlotPage)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def managed_slots(request, pk):
    from rest_framework.exceptions import PermissionDenied
    schedule = DoctorSchedule.objects.select_related("facility", "department", "practitioner__staff").filter(pk=pk).first()
    if not schedule:
        raise PermissionDenied("Record is unavailable.")
    lifecycle.authorize_schedule_read(request, schedule)
    rows = Slot.objects.filter(schedule_id=pk).select_related(
        "facility", "department", "practitioner__staff").order_by("start_at")
    page = SlotPage()
    rows = page.paginate_queryset(rows, request)
    available = set(available_slots().filter(pk__in=[row.pk for row in rows]).values_list("pk", flat=True))
    data = []
    for row in rows:
        data.append({"id": row.pk, "schedule_id": row.schedule_id,
            "practitioner_name": row.practitioner.staff.full_name, "start_at": row.start_at,
            "end_at": row.end_at, "is_blocked": row.is_blocked, "available": row.pk in available,
            "lifecycle_actions": lifecycle.allowed_actions(request, row, "slot")})
    response = page.get_paginated_response(ManagedSlot(data, many=True).data)
    response["Cache-Control"] = "no-store"
    return response
