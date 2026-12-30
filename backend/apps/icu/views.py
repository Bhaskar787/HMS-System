"""Intensive care API. Needs the ipd and icu modules: ICU patients are inpatients."""
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from apps.ipd.models import Ward
from apps.ipd.selectors import admission_rows
from apps.ipd.serializers import FluidInputSerializer
from apps.ipd.views import CREATED, FacilityView

from . import selectors, serializers as s, services
from .models import IcuUnit


class IcuView(FacilityView):
    modules = ("ipd", "icu")
    default_access = ("icu.read",)
    access = {"POST": ("icu.write",)}


class SetupView(IcuView):
    access = {"GET": ("icu.configure", "icu.read")}

    @extend_schema(responses=s.IcuSetupSerializer)
    def get(self, request):
        return Response(s.IcuSetupSerializer({
            "units": selectors.current_units(self.facility), "wards": Ward.objects.filter(facility=self.facility)}).data)


class UnitListView(IcuView):
    access = {"POST": ("icu.configure",)}

    @extend_schema(request=s.IcuUnitSerializer, responses={201: s.IcuUnitSerializer})
    def post(self, request):
        """Mark a ward as ICU or HDU."""
        return Response(s.IcuUnitSerializer(
            services.add_unit(**self.valid(s.IcuUnitSerializer), **self.scope())).data, status=CREATED)


class UnitView(IcuView):
    access = {method: ("icu.configure",) for method in ("PATCH", "DELETE")}

    def unit(self, pk):
        if not IcuUnit.objects.filter(pk=pk, facility=self.facility).exists():
            raise NotFound("Unit not found.")
        return pk

    @extend_schema(request=s.IcuUnitKindSerializer(partial=False), responses=s.IcuUnitSerializer)
    def patch(self, request, pk):
        return Response(s.IcuUnitSerializer(services.change_unit(
            unit_id=self.unit(pk), **self.valid(s.IcuUnitKindSerializer), **self.scope())).data)

    @extend_schema(responses={204: None})
    def delete(self, request, pk):
        """The ward stops being intensive care. Refused while patients are in it."""
        services.end_unit(unit_id=self.unit(pk), **self.scope())
        return Response(status=status.HTTP_204_NO_CONTENT)


class PatientsView(IcuView):
    @extend_schema(responses=s.IcuPatientSerializer(many=True))
    def get(self, request):
        """Patients in intensive care now, by bed. Safe to poll."""
        rows = selectors.census(request, self.facility)
        self.viewed_poll("icu.census.viewed", count=len(rows))
        return Response(s.IcuPatientSerializer(rows, many=True).data)


class FlowsheetView(IcuView):
    @extend_schema(parameters=[s.FlowsheetQuerySerializer], responses=s.FlowsheetSerializer)
    def get(self, request, admission_id):
        """One day hour by hour, today by default."""
        admission, now = self.admission(admission_id), timezone.now()
        day = self.valid(s.FlowsheetQuerySerializer, request.query_params).get("date") or timezone.localdate(now)
        sheet = selectors.flowsheet(admission, day, now)
        if not sheet["periods"]:
            raise NotFound("This patient has not been in intensive care.")
        self.viewed("icu.flowsheet.viewed", admission)
        return Response(s.FlowsheetSerializer({**sheet, "admission": admission_rows([admission])[0]}).data)


class EntryView(IcuView):
    @extend_schema(request=s.EntryRecordSerializer, responses={201: s.FlowsheetEntrySerializer})
    def post(self, request, admission_id):
        """Record vitals, ventilator settings, GCS or a note together, or correct an earlier entry."""
        entry = services.record_entry(
            admission_id=self.admission(admission_id).pk, **self.valid(s.EntryRecordSerializer), **self.scope())
        return Response(s.FlowsheetEntrySerializer(entry).data, status=CREATED)


class IcuFluidView(IcuView):
    @extend_schema(request=FluidInputSerializer, responses={201: s.FluidSerializer})
    def post(self, request, admission_id):
        row = services.record_fluid(
            admission_id=self.admission(admission_id).pk, **self.valid(FluidInputSerializer), **self.scope())
        return Response(s.FluidSerializer(row).data, status=CREATED)


class SofaView(IcuView):
    @extend_schema(request=s.SofaInputSerializer, responses={201: s.SofaSerializer})
    def post(self, request, admission_id):
        row = services.record_sofa(
            admission_id=self.admission(admission_id).pk, **self.valid(s.SofaInputSerializer), **self.scope())
        return Response(s.SofaSerializer(row).data, status=CREATED)
