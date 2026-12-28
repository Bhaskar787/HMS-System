"""EMR API."""

from drf_spectacular.utils import extend_schema
from rest_framework import status, viewsets
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module, require_permission

from . import selectors
from .serializers import EncounterListQuerySerializer, EncounterSerializer

# Doctors have emr.write; nurses, front office and others emr.read (rbac_catalog).
CAN_READ = [require_module("emr"), require_permission("emr.read")]


class EncounterViewSet(viewsets.ViewSet):
    permission_classes = CAN_READ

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