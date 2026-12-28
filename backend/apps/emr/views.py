"""EMR API."""

from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import BasePermission
from rest_framework.response import Response

from apps.core.audit import record_security_event

from apps.identity.access import (
    department_for_request, department_scope_is_valid, facility_for_request, user_has_permission,
)

from apps.identity.permissions import require_module, require_permission

from . import selectors, services
from .serializers import EncounterListQuerySerializer, EncounterSerializer, VitalsInputSerializer, VitalsSerializer

# Doctors have emr.write; nurses, front office and others emr.read (rbac_catalog).
CAN_READ = [require_module("emr"), require_permission("emr.read")]
class CanRecordVitals(BasePermission):
    """Doctors (emr.write) record vitals; so do nurses once they hold nursing.write in an
    enabled Nursing module."""

    message = "You do not have permission to record vitals."
    CODES = ("emr.write", "nursing.write")

    def has_permission(self, request, view):
        user = request.user
        if not user or not user.is_authenticated or not user.is_active or not department_scope_is_valid(request):
            return False
        facility, department = facility_for_request(request), department_for_request(request)
        return any(user_has_permission(user, code, facility=facility, department=department) for code in self.CODES)


CAN_RECORD_VITALS = [require_module("emr"), CanRecordVitals]


class EncounterViewSet(viewsets.ViewSet):
    permission_classes = CAN_READ
        
    def get_permissions(self):
        if self.action == "vitals" and self.request.method == "POST":
            return [permission() for permission in CAN_RECORD_VITALS]
        return super().get_permissions()

    def _queryset(self, request):
        facility = facility_for_request(request)
        if facility is None:
            return None, None
        return facility, selectors.visible_encounters(facility)

    @extend_schema(parameters=[EncounterListQuerySerializer], responses=EncounterSerializer(many=True))
    def list(self, request):
        """Encounters for one appointment, one walk-in ticket, or one patient (newest first)."""
        facility, queryset = self._queryset(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        query = EncounterListQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        filters = query.validated_data
        if "appointment" in filters:
            queryset = queryset.filter(appointment_id=filters["appointment"])
        if "walk_in_ticket" in filters:
            queryset = queryset.filter(walk_in_ticket_id=filters["walk_in_ticket"])
        if "patient" in filters:
            queryset = queryset.filter(patient_id=filters["patient"])
        if "status" in filters:
            queryset = queryset.filter(status=filters["status"])
        rows = list(queryset[:50])
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.encounter.listed",
            result="success", resource_type="encounter", resource_id="",
            metadata={"filters": sorted(filters), "count": len(rows)},
        )
        return Response(EncounterSerializer(rows, many=True).data)

    @extend_schema(responses=EncounterSerializer)
    def retrieve(self, request, pk=None):
        """One encounter (every view of clinical data is audited, report section 7)."""
        facility, queryset = self._queryset(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        encounter = queryset.filter(pk=pk).first() if str(pk).isdigit() else None
        if encounter is None:
            return Response({"detail": "Encounter not found."}, status=status.HTTP_404_NOT_FOUND)
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.encounter.viewed",
            result="success", resource_type="encounter", resource_id=encounter.pk,
        )
        return Response(EncounterSerializer(encounter).data)
    
    
    @extend_schema(methods=["GET"], responses=VitalsSerializer(many=True))
    @extend_schema(methods=["POST"], request=VitalsInputSerializer, responses={201: VitalsSerializer})
    @action(detail=True, methods=["get", "post"], url_path="vitals")
    def vitals(self, request, pk=None):
        """GET: every vitals set of this visit, newest first. POST: record a new set
        (a correction is a new set with "corrects": <id of the wrong set>)."""
        facility, queryset = self._queryset(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        encounter = queryset.filter(pk=pk).first() if str(pk).isdigit() else None
        if encounter is None:
            return Response({"detail": "Encounter not found."}, status=status.HTTP_404_NOT_FOUND)

        if request.method == "GET":
            rows = list(selectors.vitals_for_encounter(encounter.pk))
            record_security_event(
                request=request, actor=request.user, facility=facility, action="emr.vitals.viewed",
                result="success", resource_type="encounter", resource_id=encounter.pk,
            )
            return Response(VitalsSerializer(rows, many=True).data)

        data = VitalsInputSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        try:
            vitals = services.record_vitals(
                encounter.pk, values=values, recorded_by=request.user, taken_at=values.pop("taken_at", None),
                note=values.pop("note", ""), corrects_id=values.pop("corrects", None),
            )
        except services.EncounterError as problem:
            return Response({"detail": str(problem)}, status=status.HTTP_409_CONFLICT)
        record_security_event(
            request=request, actor=request.user, facility=facility, action="emr.vitals.recorded",
            result="success", resource_type="vitals", resource_id=vitals.pk,
            metadata={"encounter_id": encounter.pk, "corrects_id": vitals.corrects_id},
        )
        return Response(VitalsSerializer(vitals).data, status=status.HTTP_201_CREATED)