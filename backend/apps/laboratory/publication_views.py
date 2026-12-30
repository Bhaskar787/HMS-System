from django.shortcuts import get_object_or_404
from drf_spectacular.utils import extend_schema
from rest_framework.exceptions import PermissionDenied
from rest_framework.response import Response

from . import publication_selectors, publication_services, report_services
from .models import LabReportPublication
from .order_access import REPORT_AMEND, REPORT_DISCLOSE, REPORT_HISTORY, REPORT_INTERNAL_READ, REPORT_ISSUE, authorize_order
from .order_views import ORDER_CONTEXT
from .publication_serializers import (
    ReportAmendInput, ReportDiscloseInput, ReportIssueInput, ReportLifecycleData, ReportPublicationData,
    ReportWithdrawalInput, ReportWithdrawalPreviewData, ReportWithdrawalPreviewInput,
)
from .report_views import COMMAND, ReportView, _report_responses
from .views import CataloguePagination

Action = LabReportPublication.Action


class ReportLifecycleView(ReportView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=_report_responses(ReportLifecycleData))
    def get(self, request, version_id):
        scopes = {}
        for permission in (REPORT_INTERNAL_READ, REPORT_ISSUE, REPORT_DISCLOSE, REPORT_AMEND, REPORT_HISTORY):
            try:
                scopes[permission] = authorize_order(request, permission, bench=True)
            except PermissionDenied:
                continue
        if not scopes:
            raise PermissionDenied("A scoped report lifecycle grant is required.")
        rows = report_services.versions_in(next(iter(scopes.values())))
        row = get_object_or_404(publication_selectors.facts(report_services.eligibility(rows)), pk=version_id)
        report_services._audit(request, row.report, "lifecycle_viewed", version=row.number)
        return Response(ReportLifecycleData(publication_selectors.lifecycle_data(row, scopes)).data)


class ReportPublicationHistoryView(ReportView):
    pagination_class = CataloguePagination

    @extend_schema(parameters=ORDER_CONTEXT, responses=_report_responses(ReportPublicationData(many=True)))
    def get(self, request, report_id):
        scope = authorize_order(request, REPORT_HISTORY, bench=True)
        report = get_object_or_404(report_services.reports_in(scope), pk=report_id)
        report_services._audit(request, report, "lifecycle_history_viewed")
        return self.list_data(report.publications.all(), ReportPublicationData)


class ReportIssueView(ReportView):
    @extend_schema(parameters=COMMAND, request=ReportIssueInput,
                   responses=_report_responses(ReportPublicationData, mutation=True))
    def post(self, request, version_id):
        event = publication_services.decide(request, version_id, Action.ISSUE, **self.validate(ReportIssueInput))
        return Response(ReportPublicationData(event).data)


class ReportDiscloseView(ReportView):
    @extend_schema(parameters=COMMAND, request=ReportDiscloseInput,
                   responses=_report_responses(ReportPublicationData, mutation=True))
    def post(self, request, version_id):
        event = publication_services.decide(request, version_id, Action.DISCLOSE, **self.validate(ReportDiscloseInput))
        return Response(ReportPublicationData(event).data)


class ReportAmendView(ReportView):
    @extend_schema(parameters=COMMAND, request=ReportAmendInput,
                   responses=_report_responses(ReportPublicationData, mutation=True))
    def post(self, request, report_id):
        data = self.validate(ReportAmendInput)
        version_id = data.pop("version_id")
        event = publication_services.decide(request, version_id, Action.AMEND, report_id=report_id, **data)
        return Response(ReportPublicationData(event).data)


class ReportWithdrawalPreviewView(ReportView):
    @extend_schema(parameters=ORDER_CONTEXT, request=ReportWithdrawalPreviewInput,
                   responses=_report_responses(ReportWithdrawalPreviewData, mutation=True))
    def post(self, request, version_id):
        data = publication_services.preview_withdrawal(request, version_id, **self.validate(ReportWithdrawalPreviewInput))
        return Response(ReportWithdrawalPreviewData(data).data)


class ReportWithdrawalView(ReportView):
    @extend_schema(parameters=COMMAND, request=ReportWithdrawalInput,
                   responses=_report_responses(ReportPublicationData, mutation=True))
    def post(self, request, version_id):
        data = self.validate(ReportWithdrawalInput)
        data.pop("confirmed")
        event = publication_services.decide(request, version_id, Action.WITHDRAW, **data)
        return Response(ReportPublicationData(event).data)
