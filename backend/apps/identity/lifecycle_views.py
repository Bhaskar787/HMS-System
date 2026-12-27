"""Explicit administration lifecycle actions with short-lived confirmations."""
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import Throttled
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle

from apps.core.models import Department, Facility
from . import lifecycle_services as services
from .access import facility_for_request
from .models import StaffProfile


class LifecycleInput(serializers.Serializer):
    confirmation = serializers.CharField(max_length=128, write_only=True)
    reason = serializers.ChoiceField(choices=services.REASONS)
    confirmed = serializers.BooleanField()
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, trim_whitespace=False, max_length=256)


class LifecyclePreview(serializers.Serializer):
    dependencies = serializers.ListField(child=serializers.CharField())
    blockers = serializers.ListField(child=serializers.CharField())
    confirmation = serializers.CharField(allow_null=True)


class LifecycleResult(serializers.Serializer):
    id = serializers.IntegerField()
    state = serializers.CharField()


class ReauthenticationThrottle(UserRateThrottle):
    rate = "5/min"
    scope = "lifecycle_reauthentication"


def _resource(request, kind, identifier):
    if kind == "staff":
        from django.shortcuts import get_object_or_404
        facility = facility_for_request(request)
        return get_object_or_404(StaffProfile, facility=facility, staff_code=identifier).pk
    return identifier


def _handle(request, kind, identifier, action):
    resource_id = _resource(request, kind, identifier)
    if request.method == "GET":
        result = services.preview(request, kind, resource_id, action)
        response = Response(result)
        response["Cache-Control"] = "no-store"
        return response
    if kind == "facility" or (kind == "staff" and action == "depart"):
        throttle = ReauthenticationThrottle()
        if not throttle.allow_request(request, None):
            raise Throttled(wait=throttle.wait())
    payload = LifecycleInput(data=request.data)
    payload.is_valid(raise_exception=True)
    return Response(services.apply(request, kind, resource_id, action, **payload.validated_data))


@extend_schema(methods=["GET"], responses=LifecyclePreview)
@extend_schema(methods=["POST"], request=LifecycleInput, responses=LifecycleResult)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def facility_lifecycle(request, facility_id, action):
    return _handle(request, "facility", facility_id, action)


@extend_schema(methods=["GET"], responses=LifecyclePreview)
@extend_schema(methods=["POST"], request=LifecycleInput, responses=LifecycleResult)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def department_lifecycle(request, department_id, action):
    return _handle(request, "department", department_id, action)


@extend_schema(methods=["GET"], responses=LifecyclePreview)
@extend_schema(methods=["POST"], request=LifecycleInput, responses=LifecycleResult)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def staff_lifecycle(request, staff_code, action):
    return _handle(request, "staff", staff_code, action)
