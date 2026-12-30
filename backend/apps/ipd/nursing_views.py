"""Nursing API (charts, medicines, shift handover). Needs both the ipd and nursing modules."""
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import NotFound
from rest_framework.response import Response
from rest_framework.throttling import SimpleRateThrottle

from apps.core.modules import is_module_enabled
from apps.emr.selectors import vitals_for_encounter
from apps.emr.serializers import VitalsInputSerializer, VitalsSerializer, person_name
from apps.stores.models import InventoryItem

from . import nursing, selectors, serializers as s
from .models import MedicationOrder, ShiftHandover, Ward, WardNote
from .views import CREATED, FacilityView, NotesView


class NursingView(FacilityView):
    modules = ("ipd", "nursing")
    default_access = ("nursing.read",)
    access = {"POST": ("nursing.write",)}


class WorklistView(NursingView):
    @extend_schema(parameters=[s.WorklistQuerySerializer], responses=s.WorklistSerializer)
    def get(self, request):
        """Admitted patients by bed, with doses waiting. Safe to poll."""
        ward = self.valid(s.WorklistQuerySerializer, request.query_params).get("ward")
        rows = selectors.worklist(request, self.facility, ward)
        self.viewed_poll("nursing.worklist.viewed", count=len(rows))
        return Response(s.WorklistSerializer(
            {"wards": Ward.objects.filter(facility=self.facility), "patients": rows}).data)


class NursingNotesView(NotesView):
    modules, default_access, access = NursingView.modules, NursingView.default_access, NursingView.access
    kind, input_serializer = WardNote.Kind.NURSING, s.NursingNoteInputSerializer

    @extend_schema(responses=s.NoteSerializer(many=True))
    def get(self, request, admission_id):
        return self.notes(admission_id)

    @extend_schema(request=s.NursingNoteInputSerializer, responses={201: s.NoteSerializer})
    def post(self, request, admission_id):
        return self.add(admission_id)


class VitalsView(NursingView):
    @extend_schema(responses=VitalsSerializer(many=True))
    def get(self, request, admission_id):
        admission = self.admission(admission_id)
        self.viewed("nursing.vitals.viewed", admission)
        return Response(VitalsSerializer(vitals_for_encounter(admission.encounter_id), many=True).data)

    @extend_schema(request=VitalsInputSerializer, responses={201: VitalsSerializer})
    def post(self, request, admission_id):
        vitals = nursing.record_vitals(
            admission_id=self.admission(admission_id).pk, values=self.valid(VitalsInputSerializer), **self.scope())
        return Response(VitalsSerializer(vitals).data, status=CREATED)


class FluidsView(NursingView):
    def chart(self, admission):
        return s.FluidChartSerializer(selectors.fluid_chart(admission, timezone.now())).data

    @extend_schema(responses=s.FluidChartSerializer)
    def get(self, request, admission_id):
        admission = self.admission(admission_id)
        self.viewed("nursing.fluids.viewed", admission)
        return Response(self.chart(admission))

    @extend_schema(request=s.FluidInputSerializer, responses={201: s.FluidChartSerializer})
    def post(self, request, admission_id):
        admission = self.admission(admission_id)
        nursing.record_fluid(admission_id=admission.pk, **self.valid(s.FluidInputSerializer), **self.scope())
        return Response(self.chart(admission), status=CREATED)


# ---------------------------------------------------------------- medicines

class ChartView(NursingView):
    @extend_schema(parameters=[s.ChartQuerySerializer], responses=s.ChartSerializer)
    def get(self, request, admission_id):
        """The medication chart (MAR) for one day, today by default."""
        admission, now = self.admission(admission_id), timezone.now()
        day = self.valid(s.ChartQuerySerializer, request.query_params).get("date") or timezone.localdate(now)
        self.viewed("nursing.mar.viewed", admission)
        return Response(s.ChartSerializer(
            {"date": day, "now": now, "orders": selectors.medication_chart(admission, day, now)}).data)


class OrderListView(NursingView):
    access = {"POST": ("ipd.write",)}

    @extend_schema(request=s.OrderInputSerializer, responses={201: s.OrderSerializer})
    def post(self, request, admission_id):
        order = nursing.order_medicine(
            admission_id=self.admission(admission_id).pk, **self.valid(s.OrderInputSerializer), **self.scope())
        return Response(s.OrderSerializer(order).data, status=CREATED)


class OneOrderView(NursingView):
    def order(self, order_id):
        if not MedicationOrder.objects.filter(pk=order_id, admission__in=self.admissions()).exists():
            raise NotFound("Medicine order not found.")
        return order_id


class StopOrderView(OneOrderView):
    access = {"POST": ("ipd.write",)}

    @extend_schema(request=s.ReasonSerializer, responses=s.OrderSerializer)
    def post(self, request, order_id):
        order = nursing.stop_order(order_id=self.order(order_id), **self.valid(s.ReasonSerializer), **self.scope())
        return Response(s.OrderSerializer(order).data)


class SecondNurseThrottle(SimpleRateThrottle):
    """The dose endpoint checks a colleague's password, so guessing is limited like a login."""

    scope = "login"

    def get_cache_key(self, request, view):
        nurse = request.data.get("second_nurse") if hasattr(request.data, "get") else None
        if not isinstance(nurse, dict):
            return None
        name = str(nurse.get("username", "")).strip().lower()[:150]
        return self.cache_format % {"scope": "second_nurse", "ident": f"{request.user.pk}:{name}"}


class DosesView(OneOrderView):
    throttle_classes = [SecondNurseThrottle]

    @extend_schema(request=s.DoseInputSerializer, responses={201: s.DoseSerializer})
    def post(self, request, order_id):
        """Record a dose as given, held, refused or missed, or correct an earlier record."""
        dose = nursing.record_dose(order_id=self.order(order_id), **self.valid(s.DoseInputSerializer), **self.scope())
        return Response(s.DoseSerializer(dose).data, status=CREATED)


class DrugItemsView(NursingView):
    access = {"GET": ("ipd.write",)}

    @extend_schema(parameters=[s.DrugQuerySerializer], responses=s.DrugItemSerializer(many=True))
    def get(self, request):
        """Medicines on the hospital's stock list, for the order form. Empty when stores is off."""
        query = self.valid(s.DrugQuerySerializer, request.query_params)["q"]
        items = InventoryItem.objects.none()
        if is_module_enabled(self.facility, "stores"):
            items = InventoryItem.objects.filter(
                Q(name__icontains=query) | Q(generic_name__icontains=query), facility=self.facility, is_active=True,
                category=InventoryItem.Category.DRUG)[:20]
        return Response(s.DrugItemSerializer(items, many=True).data)


# ---------------------------------------------------------------- shift handover

class HandoverBase(NursingView):
    def rows(self, handovers):
        visible = set(self.admissions().values_list("pk", flat=True))
        rows = []
        for row in handovers:
            items = list(row.items.all())
            shown = [item for item in items if item.admission_id in visible]
            rows.append({
                "id": row.pk, "ward_name": row.ward.name, "shift": row.shift, "summary": row.summary,
                "created_at": row.created_at, "written_by_name": person_name(row.created_by),
                "is_mine": row.created_by_id == self.request.user.pk, "items": shown, "hidden_count": len(items) - len(shown),
                "acknowledgement": getattr(row, "acknowledgement", None),
            })
        return rows

    def handovers(self):
        return ShiftHandover.objects.filter(facility=self.facility).select_related(
            "ward", "created_by__staff_profile", "acknowledgement__created_by__staff_profile",
        ).prefetch_related("items__admission__patient")

    def one(self, handover, **options):
        return Response(s.HandoverSerializer(self.rows(self.handovers().filter(pk=handover.pk))[0]).data, **options)


class HandoverListView(HandoverBase):
    @extend_schema(parameters=[s.WorklistQuerySerializer], responses=s.HandoverSerializer(many=True))
    def get(self, request):
        """The newest 30 handovers, optionally of one ward."""
        ward, handovers = self.valid(s.WorklistQuerySerializer, request.query_params).get("ward"), self.handovers()
        rows = self.rows((handovers.filter(ward_id=ward) if ward else handovers)[:30])
        self.viewed("nursing.handover.listed", kind="shift_handover", count=len(rows))
        return Response(s.HandoverSerializer(rows, many=True).data)

    @extend_schema(request=s.HandoverInputSerializer, responses={201: s.HandoverSerializer})
    def post(self, request):
        data = dict(self.valid(s.HandoverInputSerializer))
        ids = {item["admission_id"] for item in data.get("items", [])}
        if self.admissions().filter(pk__in=ids).count() != len(ids):
            raise NotFound("Admission not found.")
        return self.one(nursing.write_handover(**data, **self.scope()), status=CREATED)


class AcknowledgeView(HandoverBase):
    @extend_schema(request=s.AcknowledgeSerializer, responses=s.HandoverSerializer)
    def post(self, request, handover_id):
        if not ShiftHandover.objects.filter(pk=handover_id, facility=self.facility).exists():
            raise NotFound("Handover not found.")
        return self.one(nursing.acknowledge_handover(
            handover_id=handover_id, **self.valid(s.AcknowledgeSerializer), **self.scope()))
