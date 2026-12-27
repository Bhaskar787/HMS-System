"""Private, scoped patient department access management API."""
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from apps.core.models import Department
from apps.identity.access import department_for_request, user_has_permission
from apps.identity.permissions import require_module
from apps.portal.lifecycle_views import ReauthenticationThrottle
from . import access_services as service
from .models import PatientDepartmentAccessGrant as Grant, PatientDepartmentAccessRequest as AccessRequest
from .selectors import authorized_patients, visible_patient_queryset

ACCESS = [IsAuthenticated, require_module("registration")]


class PatientAccessRequestInput(serializers.Serializer):
    patient = serializers.UUIDField()
    department = serializers.IntegerField(min_value=1)
    purpose = serializers.ChoiceField(choices=AccessRequest.Purpose.choices)
    expires_at = serializers.DateTimeField()


class PatientAccessDecisionInput(serializers.Serializer):
    action = serializers.ChoiceField(choices=("approve", "reject"))
    reason = serializers.ChoiceField(choices=service.DECISION_REASONS)


class PatientAccessRevokeInput(serializers.Serializer):
    reason = serializers.ChoiceField(choices=service.REVOKE_REASONS)


class PatientAccessConfirmation(serializers.Serializer):
    confirmation = serializers.CharField(max_length=128, write_only=True)
    password = serializers.CharField(max_length=256, trim_whitespace=False, write_only=True)
    confirmed = serializers.BooleanField()


class PatientAccessPreview(serializers.Serializer):
    dependencies = serializers.ListField(child=serializers.CharField())
    blockers = serializers.ListField(child=serializers.CharField())
    confirmation = serializers.CharField(allow_null=True)


class PatientAccessRequestRecord(serializers.Serializer):
    id = serializers.UUIDField()
    patient_id = serializers.UUIDField()
    department_id = serializers.IntegerField()
    purpose = serializers.CharField()
    requested_expires_at = serializers.DateTimeField()
    expires_at = serializers.DateTimeField()
    status = serializers.CharField()
    requester_id = serializers.IntegerField()
    created_at = serializers.DateTimeField()
    decided_by_id = serializers.IntegerField(allow_null=True)
    decided_at = serializers.DateTimeField(allow_null=True)
    decision_reason = serializers.CharField(allow_blank=True)


class PatientAccessGrantRecord(serializers.Serializer):
    id = serializers.UUIDField()
    patient_id = serializers.UUIDField()
    department_id = serializers.IntegerField()
    purpose = serializers.CharField()
    issued_at = serializers.DateTimeField()
    expires_at = serializers.DateTimeField()
    closure = serializers.CharField()
    closed_at = serializers.DateTimeField(allow_null=True)
    issued_by_id = serializers.IntegerField()
    closed_by_id = serializers.IntegerField(allow_null=True)
    closure_reason = serializers.CharField(allow_blank=True)


def private(data, status=200):
    response = Response(data, status=status)
    response["Cache-Control"] = "no-store"
    return response


class AccessPagination(PageNumberPagination):
    page_size = 50


def page_records(request, rows, serializer):
    paginator = AccessPagination()
    page = paginator.paginate_queryset(rows, request)
    return private({"results": serializer(page, many=True).data,
                    "count": paginator.page.paginator.count,
                    "next": paginator.get_next_link(), "previous": paginator.get_previous_link()})


class PatientAccessRequestPage(serializers.Serializer):
    results = PatientAccessRequestRecord(many=True)
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)


class PatientAccessGrantPage(serializers.Serializer):
    results = PatientAccessGrantRecord(many=True)
    count = serializers.IntegerField()
    next = serializers.URLField(allow_null=True)
    previous = serializers.URLField(allow_null=True)


def validated(cls, data):
    value = cls(data=data)
    value.is_valid(raise_exception=True)
    return value.validated_data


def _visibility(request):
    facility, _ = service.context(request)
    wide = all(service.has_wide(request, facility, p) for p in ("registration.read", service.GRANT))
    revoke = all(service.has_wide(request, facility, p) for p in ("registration.read", service.REVOKE))
    return facility, wide or revoke


@extend_schema(responses=PatientAccessRequestPage)
@api_view(["GET"])
@permission_classes(ACCESS)
def access_requests(request):
    facility, manage = _visibility(request)
    rows = AccessRequest.objects.filter(facility=facility, patient__in=visible_patient_queryset(facility)).order_by("-created_at")
    if not manage:
        patients = authorized_patients(request, facility, ("registration.read", "registration.write"))
        rows = rows.filter(requester=request.user, patient__in=patients)
        if not all(user_has_permission(request.user, code, facility=facility)
                   for code in ("registration.read", "registration.write")):
            rows = rows.filter(department=department_for_request(request))
    response = page_records(request, rows, PatientAccessRequestRecord)
    for item in response.data["results"]:
        if item["status"] == "pending" and parse_datetime(item["expires_at"]) <= timezone.now():
            item["status"] = "expired"
    return response


@extend_schema(responses=PatientAccessGrantPage)
@api_view(["GET"])
@permission_classes(ACCESS)
def access_grants(request):
    facility, manage = _visibility(request)
    rows = Grant.objects.filter(facility=facility, patient__in=visible_patient_queryset(facility)).order_by("-issued_at")
    if not manage:
        department = department_for_request(request)
        patients = authorized_patients(request, facility)
        rows = rows.filter(department=department, patient__in=patients, closed_at__isnull=True,
                           expires_at__gt=timezone.now())
    return page_records(request, rows, PatientAccessGrantRecord)


@extend_schema(responses=None)
@api_view(["GET"])
@permission_classes(ACCESS)
def access_departments(request):
    facility, _ = service.context(request)
    if not any(user_has_permission(request.user, p, facility=facility, department=department_for_request(request))
               for p in ("registration.write", service.GRANT, service.REVOKE)):
        service.unavailable()
    rows = Department.objects.filter(facility=facility, is_active=True)
    if not any(user_has_permission(request.user, p, facility=facility)
               for p in ("registration.write", service.GRANT, service.REVOKE)):
        department = department_for_request(request)
        rows = rows.filter(pk=department.pk) if department else rows.none()
    return private(list(rows.values("id", "code", "name")))


@extend_schema(operation_id="patient_access_request_preview", request=PatientAccessRequestInput, responses=PatientAccessPreview)
@api_view(["POST"])
@permission_classes(ACCESS)
@throttle_classes([ReauthenticationThrottle])
def request_preview(request):
    v = validated(PatientAccessRequestInput, request.data)
    return private(service.preview_request(request, v["patient"], v["department"], v["purpose"], v["expires_at"]))


class PatientAccessCreateInput(PatientAccessRequestInput, PatientAccessConfirmation):
    pass


@extend_schema(request=PatientAccessCreateInput, responses=PatientAccessRequestRecord)
@api_view(["POST"])
@permission_classes(ACCESS)
@throttle_classes([ReauthenticationThrottle])
def request_create(request):
    v = validated(PatientAccessCreateInput, request.data)
    row = service.create_request(request, v["patient"], v["department"], v["purpose"], v["expires_at"],
                                 v["confirmation"], v["password"], v["confirmed"])
    return private(PatientAccessRequestRecord(row).data, 201)


class PatientAccessDecideInput(PatientAccessDecisionInput, PatientAccessConfirmation):
    pass


@extend_schema(operation_id="patient_access_decision_preview", request=PatientAccessDecisionInput, responses=PatientAccessPreview)
@api_view(["POST"])
@permission_classes(ACCESS)
@throttle_classes([ReauthenticationThrottle])
def decision_preview(request, row_id):
    v = validated(PatientAccessDecisionInput, request.data)
    return private(service.preview_decision(request, row_id, v["action"], v["reason"]))


@extend_schema(request=PatientAccessDecideInput, responses=PatientAccessRequestRecord)
@api_view(["POST"])
@permission_classes(ACCESS)
@throttle_classes([ReauthenticationThrottle])
def decision_apply(request, row_id):
    v = validated(PatientAccessDecideInput, request.data)
    row = service.decide(request, row_id, v["action"], v["reason"], v["confirmation"], v["password"], v["confirmed"])
    return private(PatientAccessRequestRecord(row).data)


class PatientAccessRevokeApply(PatientAccessRevokeInput, PatientAccessConfirmation):
    pass


@extend_schema(operation_id="patient_access_revoke_preview", request=PatientAccessRevokeInput, responses=PatientAccessPreview)
@api_view(["POST"])
@permission_classes(ACCESS)
@throttle_classes([ReauthenticationThrottle])
def revoke_preview(request, row_id):
    v = validated(PatientAccessRevokeInput, request.data)
    return private(service.preview_revoke(request, row_id, v["reason"]))


@extend_schema(request=PatientAccessRevokeApply, responses=PatientAccessGrantRecord)
@api_view(["POST"])
@permission_classes(ACCESS)
@throttle_classes([ReauthenticationThrottle])
def revoke_apply(request, row_id):
    v = validated(PatientAccessRevokeApply, request.data)
    row = service.revoke(request, row_id, v["reason"], v["confirmation"], v["password"], v["confirmed"])
    return private(PatientAccessGrantRecord(row).data)
