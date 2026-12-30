from django.db.models import Prefetch
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response

from apps.ipd.views import FacilityView
from apps.patients.models import PatientContact
from apps.patients.selectors import authorized_patients, search_patients
from apps.scheduling.scope import staff_scope

from . import selectors, serializers as s, services
from .models import Enquiry

FOUND_LIMIT = 20


class CallView(FacilityView):
    modules = ("call_centre",)
    default_access = ("call_centre.read",)

    def enquiry(self, enquiry_id):
        row = selectors.visible_enquiries(self.request, self.facility).filter(pk=enquiry_id).first()
        if row is None:
            raise NotFound("Enquiry not found.")
        return row

    def detail(self, enquiry_id, code=status.HTTP_200_OK):
        return Response(s.EnquiryDetailData(self.enquiry(enquiry_id)).data, status=code)


class EnquiryPagination(PageNumberPagination):
    page_size = 25
    page_size_query_param = "page_size"
    max_page_size = 100


class EnquiryListView(CallView):
    access = {"POST": ("call_centre.write",)}
    pagination_class = EnquiryPagination

    @extend_schema(parameters=[s.EnquiryQuery], responses=s.EnquiryData(many=True))
    def get(self, request):
        """The call-back worklist (`status=open`) or every call. `hidden_count` counts calls about
        patient records this user may not see."""
        filters = self.valid(s.EnquiryQuery, request.query_params.dict())
        every = selectors.filtered(Enquiry.objects.filter(facility=self.facility), user=request.user, **filters)
        rows = selectors.filtered(selectors.visible_enquiries(request, self.facility), user=request.user, **filters)
        pager = EnquiryPagination()
        page = pager.paginate_queryset(rows, request, view=self)
        response = pager.get_paginated_response(s.EnquiryData(page, many=True).data)
        # A search never says how many hidden records match it.
        response.data["hidden_count"] = 0 if filters.get("search") else every.count() - rows.count()
        self.viewed_poll("call_centre.listed", kind="enquiry")
        return response

    @extend_schema(request=s.LogInput, responses={201: s.EnquiryDetailData})
    def post(self, request):
        data = self.valid(s.LogInput)
        if data["patient_id"]:
            self.patient(data["patient_id"])
        return self.detail(services.log(request, self.facility, **data).pk, status.HTTP_201_CREATED)


class EnquiryView(CallView):
    @extend_schema(responses=s.EnquiryDetailData)
    def get(self, request, enquiry_id):
        response = self.detail(enquiry_id)
        self.viewed("call_centre.viewed", self.enquiry(enquiry_id), kind="enquiry")
        return response


class EnquiryActionView(CallView):
    access = {"POST": ("call_centre.write",)}
    http_method_names = ["post", "options"]

    def act(self, service, enquiry_id, serializer, **extra):
        self.enquiry(enquiry_id)
        service(self.request, self.facility, enquiry_id, **self.valid(serializer), **extra)
        return self.detail(enquiry_id)


class CallBackView(EnquiryActionView):
    @extend_schema(request=s.CallInput, responses=s.EnquiryDetailData)
    def post(self, request, enquiry_id):
        return self.act(services.record_call, enquiry_id, s.CallInput)


class AssignView(EnquiryActionView):
    @extend_schema(request=s.AssignInput, responses=s.EnquiryDetailData)
    def post(self, request, enquiry_id):
        return self.act(services.assign, enquiry_id, s.AssignInput)


class LinkView(EnquiryActionView):
    @extend_schema(request=s.LinkPatientInput, responses=s.EnquiryDetailData)
    def post(self, request, enquiry_id):
        self.enquiry(enquiry_id)
        self.patient(self.valid(s.LinkPatientInput)["patient_id"])
        return self.act(services.link, enquiry_id, s.LinkPatientInput)


class BookView(EnquiryActionView):
    """Needs appointments.write as well: scheduling checks it again inside the booking."""

    modules = ("call_centre", "appointments")

    @extend_schema(request=s.BookInput, responses=s.EnquiryDetailData)
    def post(self, request, enquiry_id):
        return self.act(services.book, enquiry_id, s.BookInput, scope=staff_scope(request, "appointments.write"))


class StaffView(CallView):
    @extend_schema(responses=s.PersonData(many=True))
    def get(self, request):
        """Who a call back can be assigned to."""
        return Response(s.PersonData(selectors.call_takers(self.facility), many=True).data)


class PatientSearchView(CallView):
    access = {"GET": ("call_centre.write",)}

    @extend_schema(parameters=[s.PatientQuery], responses=s.FoundPatientData(many=True))
    def get(self, request):
        query = self.valid(s.PatientQuery, request.query_params.dict())["q"]
        found, kind = search_patients(query, facility=self.facility)
        rows = list(found.filter(pk__in=authorized_patients(request, self.facility).values("pk")).prefetch_related(
            Prefetch("contacts", queryset=PatientContact.objects.filter(is_current=True)))[:FOUND_LIMIT])
        self.viewed("call_centre.patient_searched", kind="patient_search", search_kind=kind, results=len(rows))
        return Response(s.FoundPatientData(rows, many=True).data)


class AvailabilityView(CallView):
    modules = ("call_centre", "appointments")

    @extend_schema(parameters=[s.AvailabilityQuery], responses=s.AvailabilityData(many=True))
    def get(self, request):
        query = self.valid(s.AvailabilityQuery, request.query_params.dict())
        rows = selectors.doctors_on(self.facility, query["date"], query.get("department_id"))
        return Response(s.AvailabilityData(rows, many=True).data)
