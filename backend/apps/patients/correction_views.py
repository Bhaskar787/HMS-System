from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, OperationalError
from drf_spectacular.utils import extend_schema
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import ValidationError, Throttled

from apps.identity.permissions import require_module
from apps.portal.lifecycle_views import ReauthenticationThrottle
from . import corrections
from .correction_serializers import CorrectionInput, CorrectionPreview, CorrectionHistoryEntry
from .serializers import PatientOutputSerializer


def private(data):
    response = Response(data)
    response["Cache-Control"] = "no-store"
    return response


@extend_schema(request=CorrectionInput, responses=CorrectionPreview)
@api_view(["POST"])
@permission_classes([IsAuthenticated, require_module("registration")])
@throttle_classes([ReauthenticationThrottle])
def correction_preview(request, patient_id):
    data = CorrectionInput(data=request.data)
    data.is_valid(raise_exception=True)
    return private(corrections.preview(request, patient_id, data.validated_data["changes"], data.validated_data["reason"]))


@extend_schema(responses=CorrectionHistoryEntry(many=True))
@api_view(["GET"])
@permission_classes([IsAuthenticated, require_module("registration")])
def correction_history(request, patient_id):
    return private(CorrectionHistoryEntry(corrections.history(request, patient_id), many=True).data)


def throttle_correction(request):
    throttle = ReauthenticationThrottle()
    if not throttle.allow_request(request, None):
        raise Throttled(wait=throttle.wait())


def correct_patient(request, patient_id):
    data = CorrectionInput(data=request.data)
    data.is_valid(raise_exception=True)
    values = data.validated_data
    try:
        patient = corrections.apply(request, patient_id, values["changes"], values["reason"],
                                    values.get("confirmation"), values.get("password"))
    except OperationalError as exc:
        if getattr(exc.__cause__, "sqlstate", None) == "55P03":
            from apps.core.lifecycle import LifecycleConflict
            raise LifecycleConflict("Verification is in progress. Review the correction again.") from None
        raise
    except (IntegrityError, DjangoValidationError):
        raise ValidationError("Correction conflicts with an existing record or is invalid.") from None
    return private(PatientOutputSerializer(patient).data)
