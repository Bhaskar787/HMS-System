from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module, require_permission

from .fhir import capability_statement, operation_outcome, read_resource, search_resources
from .serializers import FhirJsonSerializer

FHIR_READ = [require_module("fhir"), require_permission("fhir.read")]
SUPPORTED_RESOURCES = {
    "Patient",
    "Practitioner",
    "Encounter",
    "ServiceRequest",
    "Observation",
    "DiagnosticReport",
    "MedicationRequest",
    "Claim",
}


def _facility(request):
    facility = facility_for_request(request)
    if facility is None:
        raise PermissionDenied("Select a facility you are authorized to access.")
    return facility


def _handle_metadata(request):
    return Response(capability_statement(_facility(request)))


def _handle_search(request, resource_type: str):
    facility = _facility(request)
    try:
        bundle, err = search_resources(request, facility, resource_type, request.GET)
    except ValueError:
        return Response(
            operation_outcome("Invalid FHIR search parameter.", code="invalid"),
            status=status.HTTP_400_BAD_REQUEST,
        )
    if err:
        return Response(
            operation_outcome(err, code="not-supported"),
            status=status.HTTP_400_BAD_REQUEST,
        )
    return Response(bundle)


def _handle_read(request, resource_type: str, resource_id: str):
    facility = _facility(request)
    if resource_type not in SUPPORTED_RESOURCES:
        return Response(
            operation_outcome(f"Unsupported FHIR R4 resource type '{resource_type}'.", code="not-supported"),
            status=status.HTTP_400_BAD_REQUEST,
        )
    try:
        resource = read_resource(request, facility, resource_type, resource_id)
    except Exception:
        resource = None
    if resource is None:
        return Response(
            operation_outcome(f"{resource_type}/{resource_id} not found.", code="not-found"),
            status=status.HTTP_404_NOT_FOUND,
        )
    return Response(resource)


@extend_schema(operation_id="fhir_r4_metadata", responses=FhirJsonSerializer)
@api_view(["GET"])
@permission_classes(FHIR_READ)
def fhir_metadata(request):
    return _handle_metadata(request)


@extend_schema(operation_id="fhir_r4_search", responses=FhirJsonSerializer)
@api_view(["GET"])
@permission_classes(FHIR_READ)
def fhir_search(request, resource_type: str):
    return _handle_search(request, resource_type)


@extend_schema(operation_id="fhir_r4_read", responses=FhirJsonSerializer)
@api_view(["GET"])
@permission_classes(FHIR_READ)
def fhir_read(request, resource_type: str, resource_id: str):
    return _handle_read(request, resource_type, resource_id)


@extend_schema(exclude=True)
@api_view(["GET"])
@permission_classes(FHIR_READ)
def fhir_metadata_alias(request):
    return _handle_metadata(request)


@extend_schema(exclude=True)
@api_view(["GET"])
@permission_classes(FHIR_READ)
def fhir_search_alias(request, resource_type: str):
    return _handle_search(request, resource_type)


@extend_schema(exclude=True)
@api_view(["GET"])
@permission_classes(FHIR_READ)
def fhir_read_alias(request, resource_type: str, resource_id: str):
    return _handle_read(request, resource_type, resource_id)
