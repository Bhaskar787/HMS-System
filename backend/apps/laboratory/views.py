from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated, NotFound, PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import record_security_event
from apps.identity.access import facility_for_request

from . import selectors, services
from .authorization import APPROVE, CONFIGURE, READ, authorize
from .models import LabCategory, LabTestVersion, LabUnit
from .serializers import (
    CatalogueErrorData, CatalogueQuery, CategoryData, CategoryEditInput, CategoryInput, DefinitionInput, DraftEditInput,
    PublicationInput, ReadinessData, RetirementInput, TestInput, UnitData, UnitEditInput, UnitInput, VersionData, VersionSummary,
)

CONTEXT = [
    OpenApiParameter("X-Facility-Code", str, OpenApiParameter.HEADER),
    OpenApiParameter("X-Department-Code", str, OpenApiParameter.HEADER,
                     description="Optional narrowing for published reads only."),
]


def _responses(serializer, *, created=False, mutation=False, domain="catalogue"):
    responses = {
        (201 if created else 200): serializer,
        401: OpenApiResponse(CatalogueErrorData, description="Staff authentication required."),
        403: OpenApiResponse(CatalogueErrorData, description="Module, scope or permission denied."),
        404: OpenApiResponse(CatalogueErrorData, description="Page or scoped resource unavailable."),
    }
    if mutation or domain != "catalogue":
        responses[400] = OpenApiResponse(description=f"Invalid {domain} request or references.")
    if mutation:
        conflicts = {
            "catalogue": "Version, code, date or dependency conflict.",
            "result": "Stale revision or ineligible result workflow state.",
            "review": "Stale sealed revision, reused command key or an ineligible review state.",
            "critical": "Stale notification or revision, incorrect command replay, or an ineligible workflow state.",
            "report": "Stale or ineligible report version, artifact attempt, or command replay.",
            "worklist": "Stale assignment revision or ineligible specimen or result state.",
        }
        responses[409] = OpenApiResponse(
            CatalogueErrorData, description=conflicts.get(domain, "Revision, idempotency key or order state conflict."),
        )
    return responses


class CataloguePagination(PageNumberPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100


class LaboratoryAPIView(APIView):
    def list_data(self, rows, serializer):
        pager = CataloguePagination()
        page = pager.paginate_queryset(rows, self.request, view=self)
        return pager.get_paginated_response(serializer(page, many=True).data)

    def validate(self, serializer):
        parsed = serializer(data=self.request.data)
        parsed.is_valid(raise_exception=True)
        return parsed.validated_data


class CatalogueView(LaboratoryAPIView):
    def handle_exception(self, exc):
        if isinstance(exc, (PermissionDenied, AuthenticationFailed, NotAuthenticated)):
            request = self.request
            user = request.user if request.successful_authenticator else None
            record_security_event(
                request=request, actor=user, facility=facility_for_request(request) if user else None,
                action="laboratory.catalogue.authorization_denied", result="failure", resource_type="api",
                resource_id=request.resolver_match.url_name, metadata={"method": request.method},
            )
        return super().handle_exception(exc)

class ReadinessView(CatalogueView):
    @extend_schema(parameters=CONTEXT, responses=_responses(ReadinessData))
    def get(self, request):
        facility, department = authorize(request, READ, allow_disabled=True)
        return Response(ReadinessData(selectors.readiness(facility, department)).data)


def _draft_access(request):
    try:
        return authorize(request, CONFIGURE)
    except PermissionDenied:
        return authorize(request, APPROVE)


class CatalogueListView(CatalogueView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*CONTEXT, CatalogueQuery], responses=_responses(VersionSummary(many=True)))
    def get(self, request):
        filters = CatalogueQuery(data={key: request.query_params[key] for key in ("scope", "code", "category_id")
                                       if key in request.query_params})
        filters.is_valid(raise_exception=True)
        scope = filters.validated_data["scope"]
        if scope == "drafts":
            facility, _ = _draft_access(request)
            rows = LabTestVersion.objects.filter(test__facility=facility, published_at__isnull=True)
        else:
            facility, department = authorize(request, READ)
            rows = (selectors.effective_versions(facility) if scope == "current"
                    else selectors.published_versions(facility, department))
            if department:
                rows = rows.filter(department=department)
        if "code" in filters.validated_data:
            rows = rows.filter(test__code=filters.validated_data["code"])
        if "category_id" in filters.validated_data:
            rows = rows.filter(category_id=filters.validated_data["category_id"])
        return self.list_data(rows.select_related("test").order_by("test__code", "-number"), VersionSummary)


class MasterView(CatalogueView):
    pagination_class = CataloguePagination

    def master_list(self, request, model, serializer):
        facility, _ = authorize(request, READ)
        return self.list_data(model.objects.filter(facility=facility).order_by("code"), serializer)

    def master_create(self, request, model, input_serializer, output_serializer):
        authorize(request, CONFIGURE)
        row = services.create_master(request, model, self.validate(input_serializer))
        return Response(output_serializer(row).data, status=status.HTTP_201_CREATED)


class CategoryView(MasterView):
    @extend_schema(parameters=CONTEXT, responses=_responses(CategoryData(many=True)))
    def get(self, request):
        return self.master_list(request, LabCategory, CategoryData)

    @extend_schema(parameters=CONTEXT, request=CategoryInput, responses=_responses(CategoryData, created=True, mutation=True))
    def post(self, request):
        return self.master_create(request, LabCategory, CategoryInput, CategoryData)


class UnitView(MasterView):
    @extend_schema(parameters=CONTEXT, responses=_responses(UnitData(many=True)))
    def get(self, request):
        return self.master_list(request, LabUnit, UnitData)

    @extend_schema(parameters=CONTEXT, request=UnitInput, responses=_responses(UnitData, created=True, mutation=True))
    def post(self, request):
        return self.master_create(request, LabUnit, UnitInput, UnitData)


class MasterEditView(CatalogueView):
    def edit(self, request, row_id, model, input_serializer, output_serializer):
        authorize(request, CONFIGURE)
        data = self.validate(input_serializer)
        revision = data.pop("expected_revision")
        row = services.edit_master(request, model, row_id, revision, data)
        return Response(output_serializer(row).data)


class CategoryEditView(MasterEditView):
    @extend_schema(parameters=CONTEXT, request=CategoryEditInput, responses=_responses(CategoryData, mutation=True))
    def patch(self, request, row_id):
        return self.edit(request, row_id, LabCategory, CategoryEditInput, CategoryData)


class UnitEditView(MasterEditView):
    @extend_schema(parameters=CONTEXT, request=UnitEditInput, responses=_responses(UnitData, mutation=True))
    def patch(self, request, row_id):
        return self.edit(request, row_id, LabUnit, UnitEditInput, UnitData)


class TestCreateView(CatalogueView):
    @extend_schema(parameters=CONTEXT, request=TestInput, responses=_responses(VersionData, created=True, mutation=True))
    @transaction.atomic
    def post(self, request):
        authorize(request, CONFIGURE)
        row = services.create_test(request, self.validate(TestInput))
        return Response(VersionData(row).data, status=status.HTTP_201_CREATED)


class TestVersionsView(CatalogueView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=CONTEXT, responses=_responses(VersionSummary(many=True)))
    def get(self, request, test_id):
        facility, department = authorize(request, READ)
        rows = selectors.published_versions(facility, department).filter(test_id=test_id).select_related("test")
        return self.list_data(rows, VersionSummary)

    @extend_schema(parameters=CONTEXT, request=DefinitionInput,
                   responses=_responses(VersionData, created=True, mutation=True))
    @transaction.atomic
    def post(self, request, test_id):
        authorize(request, CONFIGURE)
        row = services.create_draft(request, test_id, self.validate(DefinitionInput))
        return Response(VersionData(row).data, status=status.HTTP_201_CREATED)


class VersionView(CatalogueView):
    @extend_schema(parameters=CONTEXT, responses=_responses(VersionData))
    @transaction.atomic
    def get(self, request, version_id):
        facility, department = authorize(request, READ)
        published = selectors.published_versions(facility, department).select_related("test")
        row = published.filter(pk=version_id).first()
        if row is None:
            try:
                facility, _ = _draft_access(request)
            except PermissionDenied:
                raise NotFound() from None
            drafts = LabTestVersion.objects.select_for_update(of=("self",)).filter(
                test__facility=facility, published_at__isnull=True)
            row = get_object_or_404(drafts, pk=version_id)
        return Response(VersionData(row).data)

    @extend_schema(description="Replace the complete draft definition.", parameters=CONTEXT,
                   request=DraftEditInput, responses=_responses(VersionData, mutation=True))
    @transaction.atomic
    def patch(self, request, version_id):
        authorize(request, CONFIGURE)
        data = self.validate(DraftEditInput)
        revision = data.pop("expected_revision")
        return Response(VersionData(services.edit_draft(request, version_id, revision, data)).data)


class PublishView(CatalogueView):
    @extend_schema(parameters=CONTEXT, request=PublicationInput, responses=_responses(VersionData, mutation=True))
    @transaction.atomic
    def post(self, request, version_id):
        authorize(request, APPROVE)
        row = services.publish(request, version_id, **self.validate(PublicationInput))
        return Response(VersionData(row).data)


class RetireView(CatalogueView):
    @extend_schema(parameters=CONTEXT, request=RetirementInput, responses=_responses(VersionData, mutation=True))
    @transaction.atomic
    def post(self, request, version_id):
        authorize(request, APPROVE)
        row = services.retire(request, version_id, **self.validate(RetirementInput))
        return Response(VersionData(row).data)
