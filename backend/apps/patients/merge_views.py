"""Staff-only patient duplicate review and independently approved merges."""
from functools import wraps

from django.db import OperationalError
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.exceptions import PermissionDenied
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from apps.core import crypto
from apps.core.lifecycle import LifecycleConflict
from apps.identity.permissions import require_module
from apps.portal.lifecycle_views import ReauthenticationThrottle
from . import merge_services as service
from .models import Patient, PatientMerge, PatientMergeRequest


class RequestInput(serializers.Serializer):
    canonical_id = serializers.UUIDField()
    reason = serializers.CharField(min_length=8, max_length=500)


class SubmitInput(RequestInput):
    confirmation = serializers.CharField(max_length=128, write_only=True)
    password = serializers.CharField(max_length=256, trim_whitespace=False, write_only=True)


class ApprovalInput(serializers.Serializer):
    confirmation = serializers.CharField(max_length=128, write_only=True)
    password = serializers.CharField(max_length=256, trim_whitespace=False, write_only=True)


class PersonOutput(serializers.Serializer):
    id = serializers.UUIDField()
    uhid = serializers.CharField()
    name = serializers.CharField()
    dob = serializers.DateField(allow_null=True, required=False)
    sex = serializers.CharField(required=False)
    contacts = serializers.ListField(child=serializers.JSONField(), required=False)
    identifiers = serializers.ListField(child=serializers.JSONField(), required=False)


class CandidatesOutput(serializers.Serializer):
    source = PersonOutput()
    candidates = PersonOutput(many=True)
    truncated = serializers.BooleanField()


class PreviewOutput(serializers.Serializer):
    source = PersonOutput()
    canonical = PersonOutput()
    counts = serializers.DictField(child=serializers.IntegerField())
    dependencies_by_patient = serializers.DictField(child=serializers.JSONField())
    warnings = serializers.ListField(child=serializers.CharField())
    dependencies = serializers.ListField(child=serializers.CharField())
    blockers = serializers.ListField(child=serializers.CharField())
    confirmation = serializers.CharField(allow_null=True)
    request_id = serializers.UUIDField(required=False)
    requester = serializers.CharField(required=False)
    reason = serializers.CharField(required=False)


class RequestedOutput(serializers.Serializer):
    request_id = serializers.UUIDField()
    expires_at = serializers.DateTimeField()


class PendingOutput(serializers.Serializer):
    id = serializers.UUIDField()
    source = serializers.CharField()
    canonical = serializers.CharField()
    requester = serializers.CharField()
    expires_at = serializers.DateTimeField()


class PendingList(serializers.Serializer):
    requests = PendingOutput(many=True)


class ApprovedOutput(serializers.Serializer):
    merge_id = serializers.IntegerField()
    canonical_id = serializers.UUIDField()


class HistoryOutput(serializers.Serializer):
    id = serializers.IntegerField()
    source_id = serializers.UUIDField()
    source = serializers.CharField()
    canonical_id = serializers.UUIDField()
    canonical = serializers.CharField()
    requester = serializers.CharField()
    approver = serializers.CharField()
    merged_at = serializers.DateTimeField()
    reason = serializers.CharField()


class HistoryList(serializers.Serializer):
    merges = HistoryOutput(many=True)


class HistoricalLookupInput(serializers.Serializer):
    uhid = serializers.CharField(max_length=20)


class HistoricalLookupOutput(serializers.Serializer):
    source_id = serializers.UUIDField()
    source = serializers.CharField()
    canonical_id = serializers.UUIDField()
    canonical = serializers.CharField()
    status = serializers.CharField()


def private(data):
    response = Response(data)
    response["Cache-Control"] = "no-store"
    return response


def run(operation, *args):
    try:
        return operation(*args)
    except OperationalError as exc:
        if getattr(exc.__cause__, "sqlstate", None) == "55P03":
            raise LifecycleConflict("A related record is being updated. Review again.") from None
        raise


def validated(cls, request):
    serializer = cls(data=request.data)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


@extend_schema(responses=CandidatesOutput)
@api_view(["GET"])
@permission_classes([IsAuthenticated, require_module("registration")])
def duplicate_candidates(request, patient_id):
    return private(service.candidates(request, patient_id))


@extend_schema(request=RequestInput, responses=PreviewOutput)
@api_view(["POST"])
@permission_classes([IsAuthenticated, require_module("registration")])
@throttle_classes([ReauthenticationThrottle])
def merge_preview(request, patient_id):
    data = validated(RequestInput, request)
    return private(run(service.preview_request, request, patient_id, data["canonical_id"], data["reason"]))


@extend_schema(request=SubmitInput, responses=RequestedOutput)
@api_view(["POST"])
@permission_classes([IsAuthenticated, require_module("registration")])
@throttle_classes([ReauthenticationThrottle])
def merge_request(request, patient_id):
    data = validated(SubmitInput, request)
    row = run(service.request_merge, request, patient_id, data["canonical_id"], data["reason"],
              data["confirmation"], data["password"])
    return private({"request_id": str(row.pk), "expires_at": row.expires_at})


@extend_schema(responses=PendingList)
@api_view(["GET"])
@permission_classes([IsAuthenticated, require_module("registration")])
def pending_merges(request):
    facility, _ = service.scope(request, service.MERGE, wide=True)
    rows = PatientMergeRequest.objects.filter(facility=facility, expires_at__gt=timezone.now(),
        source__is_restricted=False, canonical__is_restricted=False,
        source__registered_facility=facility, canonical__registered_facility=facility,
        execution__isnull=True).exclude(requester=request.user).select_related("source", "canonical", "requester").order_by("-created_at")[:100]
    return private({"requests": [{"id": str(r.pk), "source": r.source.uhid, "canonical": r.canonical.uhid,
        "requester": r.requester.get_username(), "expires_at": r.expires_at} for r in rows]})


@extend_schema(request=None, responses=PreviewOutput)
@api_view(["POST"])
@permission_classes([IsAuthenticated, require_module("registration")])
@throttle_classes([ReauthenticationThrottle])
def approval_preview(request, request_id):
    return private(run(service.preview_approval, request, request_id))


@extend_schema(request=ApprovalInput, responses=ApprovedOutput)
@api_view(["POST"])
@permission_classes([IsAuthenticated, require_module("registration")])
@throttle_classes([ReauthenticationThrottle])
def approve(request, request_id):
    data = validated(ApprovalInput, request)
    row = run(service.approve_merge, request, request_id, data["confirmation"], data["password"])
    return private({"merge_id": row.pk, "canonical_id": str(row.survivor_id)})


@extend_schema(parameters=[HistoricalLookupInput], responses=HistoricalLookupOutput)
@api_view(["GET"])
@permission_classes([IsAuthenticated, require_module("registration")])
def historical_lookup(request):
    from .uhid import is_valid_uhid
    from apps.core.audit import record_security_event

    facility, _ = service.scope(request, service.HISTORY, wide=True)
    data = HistoricalLookupInput(data=request.query_params)
    data.is_valid(raise_exception=True)
    uhid = data.validated_data["uhid"].upper()
    if not is_valid_uhid(uhid):
        raise NotFound("Record unavailable.")
    source = Patient.objects.select_related("merged_into").filter(
        uhid=uhid, registered_facility=facility, is_restricted=False,
        status=Patient.Status.MERGED, merged_into__registered_facility=facility,
        merged_into__is_restricted=False).first()
    if not source:
        raise NotFound("Record unavailable.")
    record_security_event(request=request, actor=request.user, facility=facility,
        action="patient.merge.history.lookup", result="success", resource_type="patient", resource_id=source.pk)
    return private({"source_id": str(source.pk), "source": source.uhid,
        "canonical_id": str(source.merged_into_id), "canonical": source.merged_into.uhid,
        "status": source.status})


@extend_schema(responses=HistoryList)
@api_view(["GET"])
@permission_classes([IsAuthenticated, require_module("registration")])
def merge_history(request, patient_id):
    facility, _ = service.scope(request, service.HISTORY, wide=True)
    from django.db.models import Q
    rows = PatientMerge.objects.filter(Q(merged_patient_id=patient_id) | Q(survivor_id=patient_id),
        survivor__registered_facility=facility, merged_patient__registered_facility=facility,
        survivor__is_restricted=False, merged_patient__is_restricted=False).select_related(
        "survivor", "merged_patient", "requested_by", "approved_by", "request").order_by("-merged_at")[:100]
    return private({"merges": [{"id": r.pk, "source_id": str(r.merged_patient_id),
        "source": r.merged_patient.uhid, "canonical_id": str(r.survivor_id), "canonical": r.survivor.uhid,
        "requester": r.requested_by.get_username(), "approver": r.approved_by.get_username(),
        "merged_at": r.merged_at, "reason": crypto.decrypt(r.request.reason_encrypted) if r.request_id else "Legacy merge"}
        for r in rows]})
