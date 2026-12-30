"""Read-through access to current, cleared synthetic reports for their patient."""
from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Exists, F, OuterRef, Prefetch, Q, Subquery
from django.db.models.fields.json import KeyTextTransform
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import AuthenticationFailed, PermissionDenied

from apps.identity.sessions import validate_session
from apps.laboratory import publication_selectors, report_services, report_storage
from apps.laboratory.models import LabOrder, LabReportPublication, LabReportResult, LabReportVersion
from apps.laboratory.order_access import require_synthetic_environment
from apps.laboratory.selectors import performing_departments
from apps.patients.models import Consent, Patient
from apps.scheduling.services import _share_lock

from .access import PortalUnavailable, portal_facility, validate_portal_selection
from .local_sms import local_otp_configuration_valid, local_provider_enabled
from .models import PatientAccount, SyntheticPortalProvenance
from .permissions import account_for

Action = LabReportPublication.Action


def _require_available(request):
    if not (settings.PORTAL_SYNTHETIC_LAB_REPORTS_ENABLED and local_provider_enabled() and local_otp_configuration_valid()):
        raise PortalUnavailable()
    try:
        require_synthetic_environment(request)
    except PermissionDenied:
        raise PortalUnavailable() from None


def reports_available(request):
    try:
        _require_available(request)
        portal_facility("laboratory")
    except (PortalUnavailable, PermissionDenied):
        return False
    return True


def locked_scope(request):
    """Lock facility/module, patient, account and user before selecting an artifact."""
    validate_portal_selection(request)
    _require_available(request)
    facility = portal_facility("laboratory", lock=True)
    account = account_for(request)
    if not account or not request.auth:
        raise AuthenticationFailed("Patient login required.")
    _share_lock(Patient, account.patient_id)
    _share_lock(PatientAccount, account.pk)
    _share_lock(get_user_model(), request.user.pk)
    user = get_user_model().objects.get(pk=request.user.pk)
    validate_session(user, request.auth, "patient", request=request)
    provenance = SyntheticPortalProvenance.objects.filter(
        account_id=account.pk, account__user=user, account__patient_id=account.patient_id, account__is_active=True,
        account__is_verified=False, account__phone_verified_at__isnull=True,
    ).first()
    if not provenance or not Consent.objects.filter(
        patient_id=account.patient_id, kind=Consent.Kind.PORTAL_LINK, withdrawn_at__isnull=True,
    ).exists():
        raise PermissionDenied("Laboratory reports are unavailable for this account.")
    return facility, account, provenance


def visible_versions(facility, account, provenance):
    owned = LabReportVersion.objects.filter(
        report__facility=facility, report__order__facility=facility, report__order__patient_id=account.patient_id,
        report__order__synthetic_provenance=provenance, report__order__source=LabOrder.Source.SYNTHETIC,
        report__order__performing_department__in=performing_departments(facility),
        sealed_at__isnull=False,
    )
    rows = publication_selectors.facts(report_services.eligibility(owned))
    issue = LabReportPublication.objects.filter(version_id=OuterRef("pk"), action=Action.ISSUE, artifact__status="ready")
    clearance = LabReportPublication.objects.filter(version_id=OuterRef("pk"), action=Action.DISCLOSE)
    return rows.annotate(
        issued_at=Subquery(issue.values("created_at")[:1]),
        issued_artifact_id=Subquery(issue.values("artifact_id")[:1]),
        cleared_artifact_id=Subquery(clearance.values("artifact_id")[:1]),
    ).filter(
        ordinary_eligible=True, critical_blocker="", last_issue_id=F("pk"), artifact_ready=True,
        issued_artifact_id__isnull=False, cleared_artifact_id=F("issued_artifact_id"),
    )


def report_list(rows, filters):
    if search := filters.get("q"):
        rows = rows.filter(Q(snapshot__accession__icontains=search) | Q(snapshot__report__icontains=search))
    if category := filters.get("category"):
        entries = LabReportResult.objects.filter(version_id=OuterRef("pk"), snapshot__category__iexact=category)
        rows = rows.filter(Exists(entries))
    if "issued_from" in filters:
        rows = rows.filter(issued_at__date__gte=filters["issued_from"])
    if "issued_through" in filters:
        rows = rows.filter(issued_at__date__lte=filters["issued_through"])
    return rows.order_by("-issued_at", "-id").prefetch_related(
        Prefetch("manifest", queryset=LabReportResult.objects.only("version_id", "snapshot"), to_attr="portal_entries"),
    )


def categories_for(rows):
    return list(LabReportResult.objects.filter(version__in=rows).annotate(
        label=KeyTextTransform("category", "snapshot"),
    ).exclude(label__isnull=True).order_by("label").values_list("label", flat=True).distinct()[:100])


def _summary(version, entries):
    return {
        "id": version.pk, "version": version.number, "issued_at": version.issued_at, "synthetic": True,
        "report_number": version.snapshot["report"], "accession": version.snapshot["accession"],
        "facility": version.snapshot["facility"], "department": version.snapshot["department"],
        "categories": sorted({entry.snapshot["category"] for entry in entries}),
    }


def summary(version):
    return _summary(version, version.portal_entries)


def detail(version):
    entries = list(version.manifest.all())
    return {**_summary(version, entries), "tests": [{
        "name": entry.snapshot["test"], "category": entry.snapshot["category"], "panel": entry.snapshot["panel"],
        "specimens": [{key: sample[key] for key in ("type", "collected", "received")}
                      for sample in entry.snapshot["samples"]],
        "observations": [{
            **{key: observation[key] for key in ("parameter", "type", "value", "unit", "flag")},
            "reference": {key: observation["reference"][key] for key in (
                "lower", "upper", "lower_inclusive", "upper_inclusive", "codes",
            )} if observation["reference"] else None,
        } for observation in entry.snapshot["observations"]],
    } for entry in entries]}


def verified_artifact(rows, version_id):
    row = get_object_or_404(rows.select_related("report"), pk=version_id)
    # Publication and invalidation use the same order gate. Re-read after acquiring it.
    _share_lock(LabOrder, row.report.order_id)
    row = get_object_or_404(rows, pk=row.pk)
    artifact = get_object_or_404(row.artifacts, pk=row.issued_artifact_id, status="ready")
    try:
        return row, report_storage.read(artifact.pk, artifact.content_hash, artifact.size)
    except report_storage.ArtifactStorageError:
        raise Http404 from None
