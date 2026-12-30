from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.db import DatabaseError
from django.db.models import OuterRef, Prefetch, Subquery, Value
from django.db.models.functions import Coalesce
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from rest_framework.exceptions import APIException, PermissionDenied
from rest_framework.response import Response

from . import publication_selectors, report_services, report_snapshot
from .critical_selectors import notification_state
from .models import LabCriticalNotification, LabReportArtifact, LabReportVersion
from .order_access import REPORT_AMEND, REPORT_DISCLOSE, REPORT_INTERNAL_READ, REPORT_ISSUE, REPORT_PREPARE, authorize_order
from .order_views import ORDER_CONTEXT
from .report_serializers import (
    ReportArtifactData, ReportDetailData, ReportGenerateInput, ReportIdentityData, ReportPrepareInput,
    ReportQuery, ReportReadinessData, ReportVersionData,
)
from .result_views import BenchView
from .views import CataloguePagination, _responses

COMMAND = [*ORDER_CONTEXT, OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER, required=True)]
Status = LabReportArtifact.Status


class ReportUnavailable(APIException):
    status_code = 503
    default_detail = "The internal laboratory report service is temporarily unavailable."


def _report_responses(serializer, *, created=False, mutation=False):
    return {
        **_responses(serializer, created=created, mutation=mutation, domain="report"),
        503: OpenApiResponse(description="The report service is unavailable."),
    }


def _worklist(scope, filters):
    latest = publication_selectors.facts(report_services.eligibility(LabReportVersion.objects.filter(report_id=OuterRef("pk"))))
    artifact = LabReportArtifact.objects.filter(version_id=OuterRef("version_id")).order_by("-attempt")
    rows = report_services.reports_in(scope).order_by("-created_at", "-id").annotate(
        version_id=Subquery(latest.values("id")[:1]), latest_version=Subquery(latest.values("number")[:1]),
        prepared_at=Subquery(latest.values("sealed_at")[:1]), ready=Coalesce(Subquery(latest.values("ordinary_eligible")[:1]), False),
    ).annotate(artifact_status=Coalesce(Subquery(artifact.values("status")[:1]), Value(Status.PENDING)))
    fields = {
        "accession": "order__accession", "report_number": "number", "performing_department_id": "order__performing_department_id",
        "prepared_from": "prepared_at__date__gte", "prepared_through": "prepared_at__date__lte",
        "ready": "ready", "artifact_status": "artifact_status",
    }
    return rows.filter(**{fields[name]: filters[name] for name in fields.keys() & filters.keys()})


def _version_rows(rows):
    return publication_selectors.facts(report_services.eligibility(rows)).prefetch_related(
        Prefetch("artifacts", queryset=LabReportArtifact.objects.order_by("-attempt")[:1], to_attr="latest_artifact"),
    )


def _version_data(row, can_prepare, can_read):
    artifact = next(iter(row.latest_artifact), None)
    actions, blockers = [], []
    if not row.ordinary_eligible:
        blockers.append("version_invalidated" if row.invalidated_by_id else "version_ineligible")
    elif artifact and artifact.status == Status.READY:
        if can_read:
            actions.append("download")
    else:
        if artifact is None:
            blockers.append("artifact_missing")
        else:
            blockers.append("artifact_failed" if artifact.status == Status.FAILED else "artifact_pending")
        if can_prepare and (artifact is None or artifact.status == Status.FAILED or artifact.lease_until <= timezone.now()):
            actions.append("generate")
    return {"id": row.pk, "report_id": row.report_id, "number": row.number, "template": row.template,
            "sealed_at": row.sealed_at, "eligible": row.ordinary_eligible, "invalidated_by_id": row.invalidated_by_id,
            "artifact": artifact, "available_actions": actions, "blocking_reasons": blockers}


class ReportView(BenchView):
    audit_namespace = "report"
    conflict_event = "command_rejected"

    def handle_exception(self, exc):
        known = isinstance(exc, (APIException, Http404, DjangoPermissionDenied))
        lock_conflict = isinstance(exc, DatabaseError) and getattr(exc.__cause__, "sqlstate", None) in {
            "55P03", "40P01", "40001",
        }
        # Report and renderer exceptions may contain snapshot fields. Never expose the original exception.
        return super().handle_exception(exc if known or lock_conflict else ReportUnavailable())

    def can(self, permission, order=None):
        try:
            scope = authorize_order(self.request, permission, bench=True)
        except PermissionDenied:
            return False
        return order is None or scope.orders().filter(pk=order.pk).exists()


class ReportListView(ReportView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=[*ORDER_CONTEXT, ReportQuery], responses=_report_responses(ReportIdentityData(many=True)))
    def get(self, request):
        scope = authorize_order(request, REPORT_INTERNAL_READ, bench=True)
        query = ReportQuery(data={key: request.query_params[key] for key in request.query_params if key not in {"page", "page_size"}})
        query.is_valid(raise_exception=True)
        return self.list_data(_worklist(scope, query.validated_data), ReportIdentityData)


class ReportPrepareView(ReportView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=_report_responses(ReportReadinessData))
    def get(self, request, order_id):
        scope = authorize_order(request, REPORT_PREPARE, bench=True)
        order = get_object_or_404(scope.orders(), pk=order_id)
        items = set(order.items.filter(kind="test").values_list("pk", flat=True))
        authorized = set(report_snapshot.candidates(order, request.user.pk).values_list("ordered_test_id", flat=True))
        current = report_services.eligibility(report_services.versions_in(scope).filter(report__order=order)).first()
        blockers = []
        if order.status != order.Status.IN_PROGRESS:
            blockers.append("order_not_in_progress")
        if not items or items != authorized:
            blockers.append("missing_eligible_results")
        if current and current.eligible:
            blockers.append("already_prepared")
        return Response(ReportReadinessData({
            "expected_order_revision": order.revision, "can_prepare": not blockers, "blockers": blockers,
        }).data)

    @extend_schema(parameters=COMMAND, request=ReportPrepareInput,
                   responses={**_report_responses(ReportVersionData, created=True, mutation=True), 200: ReportVersionData})
    def post(self, request, order_id):
        row, created = report_services.prepare(request, order_id, **self.validate(ReportPrepareInput))
        row = _version_rows(LabReportVersion.objects.filter(pk=row.pk)).get()
        return Response(ReportVersionData(_version_data(row, True, False)).data, status=201 if created else 200)


class ReportIdentityView(ReportView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=_report_responses(ReportIdentityData))
    def get(self, request, report_id):
        scope = authorize_order(request, REPORT_INTERNAL_READ, bench=True)
        report = get_object_or_404(_worklist(scope, {}), pk=report_id)
        report_services._audit(request, report, "viewed")
        return Response(ReportIdentityData(report).data)


class ReportVersionsView(ReportView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=ORDER_CONTEXT, responses=_report_responses(ReportVersionData(many=True)))
    def get(self, request, report_id):
        scope = authorize_order(request, REPORT_INTERNAL_READ, bench=True)
        report = get_object_or_404(report_services.reports_in(scope), pk=report_id)
        can_prepare = self.can(REPORT_PREPARE, report.order)
        pager = CataloguePagination()
        page = pager.paginate_queryset(_version_rows(report.versions.all()), request, view=self)
        report_services._audit(request, report, "history_viewed")
        return pager.get_paginated_response(ReportVersionData(
            [_version_data(row, can_prepare, True) for row in page], many=True,
        ).data)


class ReportVersionView(ReportView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=_report_responses(ReportDetailData))
    def get(self, request, version_id):
        scope = authorize_order(request, REPORT_INTERNAL_READ, bench=True)
        row = get_object_or_404(_version_rows(report_services.versions_in(scope)), pk=version_id)
        data = _version_data(row, self.can(REPORT_PREPARE, row.report.order), True)
        permissions = {permission for permission in (REPORT_ISSUE, REPORT_DISCLOSE, REPORT_AMEND)
                       if self.can(permission, row.report.order)}
        data.update(snapshot=None, results=[], unresolved_critical=[],
                    lifecycle=publication_selectors.lifecycle_data(row, permissions))
        if row.ordinary_eligible:
            results = [
                {**m.snapshot, "result_set_id": m.result_set_id, "verification_id": m.verification_id,
                 "authorization_id": m.authorization_id} for m in row.manifest.all()
            ]
            ids = [obs["critical_id"] for result in results for obs in result["observations"] if obs["critical_id"]]
            unresolved = notification_state(LabCriticalNotification.objects.filter(pk__in=ids)).exclude(
                status__in=["within_limits", "acknowledged"],
            ).values("id", "status")
            data.update(snapshot=row.snapshot, results=results, unresolved_critical=list(unresolved))
        report_services._audit(request, row.report, "version_viewed", version=row.number, eligible=row.ordinary_eligible)
        return Response(ReportDetailData(data).data)


class ReportGenerateView(ReportView):
    @extend_schema(parameters=COMMAND, request=ReportGenerateInput,
                   responses={**_report_responses(ReportArtifactData, mutation=True), 202: ReportArtifactData})
    def post(self, request, version_id):
        artifact = report_services.generate(request, version_id, **self.validate(ReportGenerateInput))
        return Response(ReportArtifactData(artifact).data, status=202 if artifact.status == Status.PENDING else 200)


class ReportPdfView(ReportView):
    @extend_schema(parameters=ORDER_CONTEXT,
                   responses={**{code: value for code, value in _report_responses(None, mutation=True).items() if code != 200},
                              (200, "application/pdf"): OpenApiTypes.BINARY})
    def get(self, request, version_id):
        data, filename = report_services.download(request, version_id)
        response = HttpResponse(data, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{filename}"'
        response["X-Content-Type-Options"] = "nosniff"
        return response
