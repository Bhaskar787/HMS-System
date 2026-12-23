from drf_spectacular.utils import extend_schema
from apps.core import schema_serializers as shapes
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import BasePermission
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from apps.core.modules import ensure_facility_modules
from apps.core.audit import record_security_event
from apps.identity.access import department_for_request, department_scope_is_valid, facility_for_request, user_has_permission
from apps.identity.permissions import require_module, require_permission
from apps.core.models import District, LocalLevel, Province

from . import selectors
from .models import Patient
from .serializers import (
    PatientUpdateSerializer,
    PatientOutputSerializer,
    PatientDirectoryQuerySerializer,
    PatientDirectoryResultSerializer,
    PatientDirectoryPageResponseSerializer,
    PatientRegistrationSerializer,
    PatientSearchQuerySerializer,
    PatientSearchResultSerializer,
    PatientSearchPageResponseSerializer,
    PatientUpdateSerializer,
)

from .services import DuplicateIdentifierError, DuplicatePatientError, register_patient as register_patient_service
from .correction_serializers import CorrectionInput
from .models import PatientCategory


class PatientCollectionPermission(BasePermission):
    """Select read or write permission from the HTTP method."""
    message = "You do not have permission to perform this patient operation."

    def has_permission(self, request, view):
        if not department_scope_is_valid(request):
            return False
        facility = facility_for_request(request)
        code = "registration.read" if request.method in ("GET", "HEAD", "OPTIONS") else "registration.write"
        if facility is None or not user_has_permission(
            request.user, code, facility=facility, department=department_for_request(request)
        ):
            return False
        if request.method in ("GET", "HEAD", "PATCH") and not user_has_permission(request.user, code, facility=facility):
            return selectors.authorized_patients(request, facility, (code,)).exists()
        return True


class PatientReadWritePermission(PatientCollectionPermission):
    pass


class PatientSearchPagination(PageNumberPagination):
    page_size = selectors.DEFAULT_PAGE_SIZE
    page_size_query_param = "page_size"
    max_page_size = selectors.MAX_PAGE_SIZE

    def get_paginated_response(self, data):
        return Response({
            "count": self.page.paginator.count,
            "next": self.get_next_link(),
            "previous": self.get_previous_link(),
            "page": self.page.number,
            "page_size": self.get_page_size(self.request),
            "results": data,
        })


def _patient_query_response(request, facility):
    query = PatientSearchQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    patients, kind = selectors.search_patients(query.validated_data["q"], facility=facility)
    patients = patients.filter(pk__in=selectors.authorized_patients(request, facility).values("pk"))
    paginator = PatientSearchPagination()
    page = paginator.paginate_queryset(patients, request)
    data = PatientSearchResultSerializer(page, many=True).data
    record_security_event(
        request=request, actor=request.user, facility=facility,
        action="patient.searched", result="success", resource_type="patient",
        resource_id="search", metadata={"by": kind, "results": len(data), "page": paginator.page.number},
    )
    return paginator.get_paginated_response(data)


def _patient_directory_response(request, facility):
    query = PatientDirectoryQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    patients, search_kind = selectors.directory_patients(facility=facility, filters=query.validated_data)
    patients = patients.filter(pk__in=selectors.authorized_patients(request, facility).values("pk"))
    paginator = PatientSearchPagination()
    page = paginator.paginate_queryset(patients, request)
    data = PatientDirectoryResultSerializer(page, many=True).data
    applied = [key for key in ("search", "q", "uhid", "gender", "date_from", "date_to") if query.validated_data.get(key)]
    record_security_event(
        request=request, actor=request.user, facility=facility,
        action="patient.directory.listed", result="success", resource_type="patient",
        resource_id="directory", metadata={"by": search_kind, "results": len(data), "page": paginator.page.number,
                                           "filters": applied},
    )
    return paginator.get_paginated_response(data)


def _visible_patients(facility):
    return Patient.objects.filter(registered_facility=facility, is_restricted=False).exclude(
        status=Patient.Status.MERGED
    ).select_related("registered_facility", "category").prefetch_related(
        "contacts", "identifiers", "addresses", "relationships"
    )


@extend_schema(
    methods=["GET"], operation_id="v1_patients_directory",
    parameters=[PatientDirectoryQuerySerializer],
    responses=PatientDirectoryPageResponseSerializer,
)
@extend_schema(methods=["POST"], request=PatientRegistrationSerializer, responses={201: PatientOutputSerializer})
@api_view(["GET", "POST"])
@permission_classes([require_module("registration"), PatientCollectionPermission])
def register_patient(request):
    facility = facility_for_request(request)
    if facility is None:
        return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
    if request.method == "GET":
        return _patient_directory_response(request, facility)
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



@extend_schema(parameters=[PatientSearchQuerySerializer], responses=PatientSearchPageResponseSerializer)
@api_view(["GET"])
@permission_classes([require_module("registration"), PatientCollectionPermission])
def search_patients(request):
    """Facility-scoped search by exact UHID, phone, or name with pagination."""
    facility = facility_for_request(request)
    if facility is None:
        return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
    return _patient_query_response(request, facility)


@extend_schema(responses=shapes.RegistrationOptions)
@api_view(["GET"])
@permission_classes([require_module("registration"), require_permission("registration.read")])
def patient_registration_options(request):
    rows = PatientCategory.objects.filter(is_active=True).order_by("name")
    return Response({
        "categories": [{"id": row.pk, "code": row.code, "name": row.name} for row in rows],
        "provinces": list(Province.objects.order_by("name").values("id", "name", "name_local")),
        "districts": list(District.objects.select_related("province").order_by("name").values(
            "id", "name", "name_local", "province_id"
        )),
        "local_levels": list(LocalLevel.objects.select_related("district").order_by("name").values(
            "id", "name", "name_local", "kind", "district_id"
        )),
    })


@extend_schema(methods=["GET"], responses=PatientOutputSerializer)
@extend_schema(methods=["PATCH"], request=CorrectionInput, responses=PatientOutputSerializer)
@api_view(["GET", "PATCH"])
@permission_classes([require_module("registration"), PatientReadWritePermission])
def patient_detail(request, patient_id):
    facility = facility_for_request(request)
    if facility is None:
        return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
    code = "registration.write" if request.method == "PATCH" else "registration.read"
    patient = _visible_patients(facility).filter(
        pk__in=selectors.authorized_patients(request, facility, (code,)).values("pk"), pk=patient_id
    ).first()
    if patient is None:
        return Response({"detail": "Patient not found."}, status=status.HTTP_404_NOT_FOUND)
    if request.method in ("GET", "HEAD"):
        record_security_event(request=request, actor=request.user, facility=facility,
            action="patient.viewed", result="success", resource_type="patient", resource_id=patient.pk, metadata={})
        return Response(PatientOutputSerializer(patient).data)

    from .correction_views import correct_patient, throttle_correction
    throttle_correction(request)
    return correct_patient(request, patient_id)
