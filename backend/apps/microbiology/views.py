"""Culture and histopathology entry. Claiming, reassigning, submitting, verifying, authorizing,
reporting and release use the laboratory's own endpoints."""
from django.db.models import OuterRef, Subquery
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.identity.models import PractitionerProfile
from apps.ipd.views import FacilityView
from apps.laboratory import result_selectors
from apps.laboratory.models import LabResultSet
from apps.laboratory.order_access import WORKLIST_READ, authorize_order, require_synthetic_environment
from apps.laboratory.order_views import ORDER_CONTEXT
from apps.laboratory.result_views import BenchView
from apps.laboratory.serializers import RevisionInput
from apps.laboratory.views import _responses

from . import selectors, serializers as s, services
from .models import Antibiotic, CultureFinding, Organism

CREATED = status.HTTP_201_CREATED


class MicrobiologyView(BenchView, FacilityView):
    """Module and permission first; bench work then passes the laboratory's own checks too."""

    modules = ("microbiology",)
    default_access = ("microbiology.read",)


# ---------------------------------------------------------------- the hospital's own lists

class SetupView(MicrobiologyView):
    access = {"GET": ("microbiology.configure", "microbiology.read")}

    @extend_schema(responses=s.SetupData)
    def get(self, request):
        return Response(s.SetupData({
            "organisms": Organism.objects.filter(facility=self.facility),
            "antibiotics": Antibiotic.objects.filter(facility=self.facility)}).data)


class EntryListView(MicrobiologyView):
    access = {"POST": ("microbiology.configure",)}
    kind, output = "", None

    def add(self):
        row = services.add_entry(self.request, self.facility, self.kind, **self.validate(s.EntryInput))
        return Response(self.output(row).data, status=CREATED)


class EntryView(MicrobiologyView):
    access = {"PATCH": ("microbiology.configure",)}
    kind, output = "", None

    def change(self, entry_id):
        get_object_or_404(services.LISTS[self.kind], pk=entry_id, facility=self.facility)
        return Response(self.output(services.set_entry_active(
            self.request, self.facility, self.kind, entry_id, **self.validate(s.EntryActiveInput))).data)


class OrganismListView(EntryListView):
    kind, output = "organism", s.OrganismData

    @extend_schema(request=s.EntryInput, responses={201: s.OrganismData})
    def post(self, request):
        return self.add()


class OrganismView(EntryView):
    kind, output = "organism", s.OrganismData

    @extend_schema(request=s.EntryActiveInput, responses=s.OrganismData)
    def patch(self, request, entry_id):
        return self.change(entry_id)


class AntibioticListView(EntryListView):
    kind, output = "antibiotic", s.AntibioticData

    @extend_schema(request=s.EntryInput, responses={201: s.AntibioticData})
    def post(self, request):
        return self.add()


class AntibioticView(EntryView):
    kind, output = "antibiotic", s.AntibioticData

    @extend_schema(request=s.EntryActiveInput, responses=s.AntibioticData)
    def patch(self, request, entry_id):
        return self.change(entry_id)


# ---------------------------------------------------------------- bench work

class PeopleView(MicrobiologyView):
    access = {"GET": ("microbiology.write", "microbiology.approve")}

    @extend_schema(responses=s.PeopleData)
    def get(self, request):
        """Who may enter results and who may report histopathology."""
        me = PractitionerProfile.objects.filter(staff__user=request.user, staff__facility=self.facility).first()
        return Response(s.PeopleData({
            "my_practitioner_id": me.pk if me else None,
            "technologists": services.practitioners(self.facility, "Lab technologist"),
            "pathologists": services.practitioners(self.facility, "Pathologist")}).data)


class WorkView(MicrobiologyView):
    access = {"GET": ("microbiology.write", "microbiology.approve")}

    def items(self, filters=None):
        scope = authorize_order(self.request, WORKLIST_READ, bench=True)
        return result_selectors.worklist(scope, filters or {}).exclude(test_version__test__specialty="")

    def item_response(self, item_id, code=status.HTTP_200_OK):
        item = get_object_or_404(result_selectors.details(self.items({"item_id": item_id})))
        results = self.result_rows(
            item.result_sets.select_related("test_version__test", "entered_by__staff_profile"))
        return Response({"item": s.WorkDetailData(item).data,
                         "results": s.SpecialistResultData(results, many=True, context=self.result_context()).data},
                        status=code)


class WorklistView(WorkView):
    @extend_schema(parameters=[*ORDER_CONTEXT, s.WorkQuery],
                   responses=_responses(s.WorkItemData(many=True), domain="worklist"))
    def get(self, request):
        query = s.WorkQuery(data={key: request.query_params[key] for key in request.query_params
                                  if key not in {"page", "page_size"}})
        query.is_valid(raise_exception=True)
        latest = LabResultSet.objects.filter(ordered_test_id=OuterRef(OuterRef("pk"))).order_by("-number").values("pk")[:1]
        rows = self.items().annotate(stage=Subquery(CultureFinding.objects.filter(
            result_set_id=Subquery(latest)).order_by("-generation").values("stage")[:1]))
        if "specialty" in query.validated_data:
            rows = rows.filter(test_version__test__specialty=query.validated_data["specialty"])
        if query.validated_data["show"] == "open":
            rows = rows.filter(pk__in=selectors.open_items().values("pk"))
        return self.list_data(rows, s.WorkItemData)


class ItemView(WorkView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=_responses(s.ItemData, domain="worklist"))
    def get(self, request, item_id):
        response = self.item_response(item_id)
        self.viewed("microbiology.item_viewed", kind="laboratory.laborderedtest")
        return response


class StartResultView(WorkView):
    access = {"POST": ("microbiology.write",)}

    @extend_schema(parameters=ORDER_CONTEXT, request=RevisionInput,
                   responses=_responses(s.ItemData, created=True, mutation=True, domain="result"))
    def post(self, request, item_id):
        services.start_result(request, item_id, **self.validate(RevisionInput))
        return self.item_response(item_id, CREATED)


class FindingView(WorkView):
    access = {"PUT": ("microbiology.write",)}

    def save(self, result_id, kind, serializer):
        data = self.validate(serializer)
        result = services.save_finding(self.request, result_id, data.pop("expected_revision"), kind, data)
        return self.item_response(result.ordered_test_id)


class CultureView(FindingView):
    @extend_schema(parameters=ORDER_CONTEXT, request=s.CultureInput,
                   responses=_responses(s.ItemData, mutation=True, domain="result"))
    def put(self, request, result_id):
        return self.save(result_id, selectors.CULTURE, s.CultureInput)


class HistologyView(FindingView):
    @extend_schema(parameters=ORDER_CONTEXT, request=s.HistologyInput,
                   responses=_responses(s.ItemData, mutation=True, domain="result"))
    def put(self, request, result_id):
        return self.save(result_id, selectors.HISTOPATHOLOGY, s.HistologyInput)


# ---------------------------------------------------------------- counts

class AntibiogramView(MicrobiologyView):
    access = {"GET": ("microbiology.antibiogram",)}

    @extend_schema(parameters=[s.AntibiogramQuery], responses=s.AntibiogramData)
    def get(self, request):
        require_synthetic_environment(request)
        query = s.AntibiogramQuery(data=request.query_params.dict())
        query.is_valid(raise_exception=True)
        data = selectors.antibiogram(self.facility, **query.validated_data)
        self.viewed("microbiology.antibiogram_viewed", kind="antibiogram")
        return Response(s.AntibiogramData(data).data)
