from django.core.exceptions import ValidationError as DjangoValidationError
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module, require_permission
from apps.patients.selectors import visible_patient_queryset

from .ai_pilots import (
    configure_ai_facility,
    generate_claim_scrub_suggestion,
    generate_consultation_draft,
    generate_demand_forecast,
    generate_icd_coding_suggestion,
    get_or_default_config,
    review_ai_suggestion,
    set_patient_ai_consent,
)
from .models import AiAuditLog, AiConsent, AiSuggestion
from .serializers import (
    AiAuditLogSerializer,
    AiConsentInputSerializer,
    AiConsentSerializer,
    AiFacilityConfigInputSerializer,
    AiFacilityConfigSerializer,
    AiGenerateDraftSerializer,
    AiSuggestionReviewSerializer,
    AiSuggestionSerializer,
)

AI_READ = [require_module("ai_pilots"), require_permission("ai_pilots.read")]
AI_WRITE = [require_module("ai_pilots"), require_permission("ai_pilots.write")]
AI_REVIEW = [require_module("ai_pilots"), require_permission("ai_pilots.review")]


def _facility(request):
    facility = facility_for_request(request)
    if facility is None:
        raise PermissionDenied("Select a facility you are authorized to access.")
    return facility


def _require_extra(request, permission_code: str):
    if not require_permission(permission_code)().has_permission(request, None):
        raise PermissionDenied("You do not have permission to perform this action.")


@extend_schema(methods=["GET"], responses=AiFacilityConfigSerializer)
@extend_schema(methods=["PUT"], request=AiFacilityConfigInputSerializer, responses=AiFacilityConfigSerializer)
@api_view(["GET", "PUT"])
@permission_classes(AI_READ)
def ai_config(request):
    facility = _facility(request)
    if request.method == "GET":
        cfg = get_or_default_config(facility)
        if cfg is None:
            return Response({
                "id": None,
                "pilots_enabled": False,
                "enabled_pilots": [],
                "adapter_version": "deterministic-rules-v1",
                "forecast_window_days": 30,
                "forecast_horizon_days": 14,
                "updated_at": None,
            })
        return Response(AiFacilityConfigSerializer(cfg).data)
    _require_extra(request, "ai_pilots.configure")
    ser = AiFacilityConfigInputSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        cfg = configure_ai_facility(
            facility=facility, actor=request.user, request=request, **ser.validated_data
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(AiFacilityConfigSerializer(cfg).data)


@extend_schema(methods=["GET"], responses=AiConsentSerializer(many=True))
@extend_schema(methods=["POST"], request=AiConsentInputSerializer, responses=AiConsentSerializer)
@api_view(["GET", "POST"])
@permission_classes(AI_READ)
def ai_consents(request):
    facility = _facility(request)
    if request.method == "GET":
        visible = visible_patient_queryset(facility)
        rows = AiConsent.objects.filter(facility=facility, patient__in=visible).select_related("patient")[:100]
        return Response(AiConsentSerializer(rows, many=True).data)
    _require_extra(request, "ai_pilots.manage_consent")
    ser = AiConsentInputSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        row = set_patient_ai_consent(
            facility=facility, actor=request.user, request=request, **ser.validated_data
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(AiConsentSerializer(row).data)


@extend_schema(methods=["GET"], responses=AiSuggestionSerializer(many=True))
@extend_schema(methods=["POST"], request=AiGenerateDraftSerializer, responses=AiSuggestionSerializer)
@api_view(["GET", "POST"])
@permission_classes(AI_READ)
def ai_suggestions(request):
    facility = _facility(request)
    if request.method == "GET":
        visible = visible_patient_queryset(facility)
        qs = AiSuggestion.objects.filter(facility=facility).filter(
            patient__isnull=True
        ) | AiSuggestion.objects.filter(facility=facility, patient__in=visible)
        pilot = (request.GET.get("pilot_type") or "").strip()
        if pilot:
            qs = qs.filter(pilot_type=pilot)
        return Response(AiSuggestionSerializer(qs.select_related("patient")[:100], many=True).data)
    _require_extra(request, "ai_pilots.write")
    ser = AiGenerateDraftSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    data = ser.validated_data
    pilot = data["pilot_type"]
    try:
        if pilot == AiSuggestion.PilotType.CONSULTATION_NOTE:
            if not data.get("encounter_id"):
                return Response({"detail": "encounter_id is required."}, status=status.HTTP_400_BAD_REQUEST)
            row = generate_consultation_draft(
                facility=facility,
                encounter_id=data["encounter_id"],
                complaint=data["complaint"],
                actor=request.user,
                request=request,
            )
        elif pilot == AiSuggestion.PilotType.ICD_CODING:
            if not data.get("encounter_id"):
                return Response({"detail": "encounter_id is required."}, status=status.HTTP_400_BAD_REQUEST)
            row = generate_icd_coding_suggestion(
                facility=facility,
                encounter_id=data["encounter_id"],
                query_text=data["query_text"],
                actor=request.user,
                request=request,
            )
        elif pilot == AiSuggestion.PilotType.CLAIM_SCRUB:
            if not data.get("invoice_id"):
                return Response({"detail": "invoice_id is required."}, status=status.HTTP_400_BAD_REQUEST)
            row = generate_claim_scrub_suggestion(
                facility=facility,
                invoice_id=data["invoice_id"],
                actor=request.user,
                request=request,
            )
        else:
            row = generate_demand_forecast(facility=facility, actor=request.user, request=request)
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(AiSuggestionSerializer(row).data, status=status.HTTP_201_CREATED)


@extend_schema(request=AiSuggestionReviewSerializer, responses=AiSuggestionSerializer)
@api_view(["POST"])
@permission_classes(AI_REVIEW)
def ai_suggestion_review(request, suggestion_id):
    facility = _facility(request)
    ser = AiSuggestionReviewSerializer(data=request.data)
    ser.is_valid(raise_exception=True)
    try:
        row = review_ai_suggestion(
            facility=facility,
            suggestion_id=suggestion_id,
            decision=ser.validated_data["decision"],
            edited_payload=ser.validated_data.get("edited_payload"),
            decision_note=ser.validated_data["decision_note"],
            actor=request.user,
            request=request,
        )
    except DjangoValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=status.HTTP_400_BAD_REQUEST)
    return Response(AiSuggestionSerializer(row).data)


@extend_schema(responses=AiAuditLogSerializer(many=True))
@api_view(["GET"])
@permission_classes(AI_READ)
def ai_audit_logs(request):
    facility = _facility(request)
    rows = AiAuditLog.objects.filter(facility=facility).select_related("actor")[:100]
    return Response(AiAuditLogSerializer(rows, many=True).data)
