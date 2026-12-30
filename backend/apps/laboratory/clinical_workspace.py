"""Treating-doctor access to current issued reports, never the internal report worklist."""
from django.db import transaction
from django.db.models import F
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from drf_spectacular.utils import OpenApiTypes, extend_schema
from rest_framework.exceptions import PermissionDenied
from rest_framework import serializers
from rest_framework.response import Response

from apps.core.modules import is_module_enabled
from apps.emr.authorization import clinical_encounters, lock_mutation_scope
from apps.emr.models import Encounter
from apps.scheduling.services import _share_lock
from . import publication_selectors, report_services, report_storage
from .models import LabOrder, LabReportVersion, LabReportArtifact
from .order_access import CLINICAL_READ, PLACE, authorize_order
from .order_services import _provenance
from .order_views import ORDER_CONTEXT, OrderView
from .views import CataloguePagination, LaboratoryAPIView
from .serializers import VersionSummary
from .selectors import effective_versions, performing_departments


class ClinicalReportData(serializers.Serializer):
    id = serializers.UUIDField()
    number = serializers.IntegerField()
    report_number = serializers.CharField(source="report.number")
    accession = serializers.CharField(source="report.order.accession")
    issued_snapshot = serializers.JSONField(source="snapshot")
    pdf_available = serializers.BooleanField()


def _scope(request, encounter_id, permission=CLINICAL_READ):
    scope = authorize_order(request, permission, lock=True)
    lock_mutation_scope(request)
    if not is_module_enabled(scope.facility, "emr"):
        raise PermissionDenied("The clinical module is disabled.")
    _, encounters = clinical_encounters(request, "emr.write" if permission == PLACE else "emr.read")
    encounter = get_object_or_404(encounters, pk=encounter_id, facility=scope.facility,
                                  department=scope.department, practitioner=scope.practitioner,
                                  status__in=Encounter.ACTIVE)
    _share_lock(Encounter, encounter.pk)
    # Lock patient before checking the current grant and report state.
    from apps.patients.models import Patient, PatientDepartmentAccessGrant
    _share_lock(Patient, encounter.patient_id)
    for pk in PatientDepartmentAccessGrant.objects.filter(
        patient_id=encounter.patient_id, department_id=scope.department.pk
    ).order_by("pk").values_list("pk", flat=True):
        _share_lock(PatientDepartmentAccessGrant, pk)
    if not encounters.filter(pk=encounter.pk, status__in=Encounter.ACTIVE).exists() or not scope.patients().filter(pk=encounter.patient_id).exists():
        raise PermissionDenied("The treatment relationship is unavailable.")
    _provenance(encounter.patient)
    return scope, encounter


def _versions(scope, encounter):
    rows = LabReportVersion.objects.filter(
        report__facility=scope.facility, report__order__patient_id=encounter.patient_id,
        sealed_at__isnull=False,
    ).select_related("report__order")
    return publication_selectors.facts(report_services.eligibility(rows)).filter(
        ordinary_eligible=True, was_issued=True, last_issue_id=F("pk"),
    )


class ClinicalWorkspaceView(OrderView):
    def finalize_response(self, request, response, *args, **kwargs):
        response = super().finalize_response(request, response, *args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


class ClinicalCatalogueView(ClinicalWorkspaceView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=VersionSummary(many=True))
    @transaction.atomic
    def get(self, request, encounter_id):
        scope, _ = _scope(request, encounter_id, PLACE)
        rows = effective_versions(scope.facility).filter(
            department__in=performing_departments(scope.facility),
        ).select_related("test").order_by("test__code", "-number")
        return self.list_data(rows, VersionSummary)


class ClinicalReportsView(ClinicalWorkspaceView):
    @extend_schema(parameters=ORDER_CONTEXT, responses=ClinicalReportData(many=True))
    @transaction.atomic
    def get(self, request, encounter_id):
        scope, encounter = _scope(request, encounter_id)
        pager = CataloguePagination()
        page = pager.paginate_queryset(_versions(scope, encounter).order_by("-sealed_at", "-pk"), request, view=self)
        data = []
        for candidate in page:
            _share_lock(LabOrder, candidate.report.order_id)
            _share_lock(LabReportVersion, candidate.pk)
            row = _versions(scope, encounter).filter(pk=candidate.pk).first()
            if not row:
                continue
            report_services._audit(request, row.report, "clinical_viewed", version=row.number)
            data.append({"id": row.pk, "number": row.number, "report": row.report,
                         "snapshot": {**row.snapshot, "results": list(row.manifest.values_list("snapshot", flat=True))}, "pdf_available": row.artifacts.filter(status="ready").exists()})
        return pager.get_paginated_response(ClinicalReportData(data, many=True).data)


class ClinicalReportPdfView(ClinicalWorkspaceView):
    @extend_schema(parameters=ORDER_CONTEXT, responses={(200, "application/pdf"): OpenApiTypes.BINARY})
    @transaction.atomic
    def get(self, request, encounter_id, version_id):
        scope, encounter = _scope(request, encounter_id)
        # Publication and specimen changes serialize on the order.
        candidate = get_object_or_404(_versions(scope, encounter), pk=version_id)
        _share_lock(LabOrder, candidate.report.order_id)
        _share_lock(LabReportVersion, candidate.pk)
        version = get_object_or_404(_versions(scope, encounter), pk=version_id)
        artifact = get_object_or_404(version.artifacts, status=LabReportArtifact.Status.READY)
        try:
            data = report_storage.read(artifact.pk, artifact.content_hash, artifact.size)
        except report_storage.ArtifactStorageError:
            raise PermissionDenied("The report artifact is unavailable.") from None
        report_services._audit(request, version.report, "clinical_pdf_downloaded", version=version.number)
        response = HttpResponse(data, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="{version.report.number}-v{version.number}.pdf"'
        response["X-Content-Type-Options"] = "nosniff"
        return response
