from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.modules import ensure_facility_modules
from apps.core.audit import record_security_event
from django.db import transaction
from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module, require_permission

from . import selectors
from .models import Patient
from .serializers import (
    PatientOutputSerializer,
    PatientRegistrationSerializer,
    PatientSearchQuerySerializer,
    PatientSearchResultSerializer,
)

from .services import DuplicateIdentifierError, DuplicatePatientError, register_patient as register_patient_service


@extend_schema(request=PatientRegistrationSerializer, responses={201: PatientOutputSerializer})
@api_view(["POST"])
@permission_classes([require_module("registration"), require_permission("registration.write")])
def register_patient(request):
    facility = facility_for_request(request)
    if facility is None:
        return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
    ensure_facility_modules(facility)
    payload = PatientRegistrationSerializer(data=request.data)
    payload.is_valid(raise_exception=True)
    try:
        with transaction.atomic():
            patient = register_patient_service(
                facility=facility,
                data=dict(payload.validated_data),
                registered_by=request.user,
            )
            record_security_event(
                request=request,
                actor=request.user,
                facility=facility,
                action="patient.registered",
                result="success",
                resource_type="patient",
                resource_id=patient.pk,
                metadata={},
            )
    except (DuplicatePatientError, DuplicateIdentifierError):
        return Response(
            {"detail": "A possible duplicate patient was found. Ask an authorized registrar to review it."},
            status=status.HTTP_409_CONFLICT,
        )
    except DjangoValidationError as exc:
        raise ValidationError(exc.message_dict if hasattr(exc, "message_dict") else exc.messages) from exc
    except IntegrityError as exc:
        # The transaction has rolled back. Do not disclose constraint or PHI details.
        raise ValidationError({"detail": "Registration data conflicts with an existing record."}) from exc
    patient = Patient.objects.select_related("registered_facility", "category").prefetch_related(
        "contacts", "identifiers"
    ).get(pk=patient.pk)
    return Response(PatientOutputSerializer(patient).data, status=status.HTTP_201_CREATED)



@extend_schema(parameters=[PatientSearchQuerySerializer], responses=PatientSearchResultSerializer(many=True))
@api_view(["GET"])
@permission_classes([require_module("registration"), require_permission("registration.read")])
def search_patients(request):
    """Find patients by UHID (exact), phone or name (at least 3 letters). Max 20 results."""
    query = PatientSearchQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    patients, kind = selectors.search_patients(query.validated_data["q"])
    results = list(patients)
    # Audit who searched and how, but never the search text (report p.37: no patient data in logs).
    record_security_event(
        request=request,
        actor=request.user,
        facility=facility_for_request(request),
        action="patient.searched",
        result="success",
        resource_type="patient",
        resource_id="search",
        metadata={"by": kind, "results": len(results)},
    )
    return Response(PatientSearchResultSerializer(results, many=True).data)