"""Seal complete reports, render outside locks, and authorize private artifact reads."""
from datetime import timedelta

from django.db import transaction
from django.db.models import BooleanField, F, Func
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import record_security_event
from apps.core.services import next_number

from . import report_snapshot, report_storage
from .models import LabOrder, LabReport, LabReportArtifact, LabReportResult, LabReportVersion
from .order_access import REPORT_INTERNAL_READ, REPORT_PREPARE, authorize_order
from .order_services import COMMAND_KEY, OrderConflict, _existing

Status = LabReportArtifact.Status
LEASE = timedelta(minutes=5)


def _audit(request, report, action, **metadata):
    record_security_event(request=request, actor=request.user, facility=report.facility,
                          action=f"laboratory.report.{action}", result="success",
                          resource_type="laboratory.labreport", resource_id=report.pk, metadata=metadata)


def _key(request):
    key = request.headers.get("Idempotency-Key", "")
    if not COMMAND_KEY.fullmatch(key):
        raise ValidationError({"idempotency_key": "A valid Idempotency-Key header is required."})
    return key


def reports_in(scope):
    return LabReport.objects.filter(order__in=scope.orders()).select_related("order", "facility")


def versions_in(scope):
    return LabReportVersion.objects.filter(report__in=reports_in(scope), sealed_at__isnull=False).select_related(
        "report__order", "report__facility",
    )


def eligibility(rows):
    return rows.annotate(eligible=Func(F("pk"), function="laboratory_report_eligible", output_field=BooleanField()))


@transaction.atomic
def prepare(request, order_id, expected_order_revision):
    scope = authorize_order(request, REPORT_PREPARE, lock=True, bench=True)
    order = _existing(scope, order_id, lock=True)
    key = _key(request)
    prior = LabReportVersion.objects.filter(requested_by=request.user, idempotency_key=key).select_related("report").first()
    if prior:
        if prior.report.order_id != order.pk or prior.expected_order_revision != expected_order_revision:
            raise OrderConflict("This key was used for a different report preparation.")
        return prior, False
    if order.revision != expected_order_revision or order.status != LabOrder.Status.IN_PROGRESS:
        raise OrderConflict("The order revision is no longer eligible for preparation.")
    entries = report_snapshot.manifest_rows(order, request.user.pk)
    if not entries:
        raise OrderConflict("Every ordered test needs a current independently authorized result.")
    report = LabReport.objects.filter(order=order).first()
    if report is None:
        series = next_number(f"facility-{order.facility_id}", "LIS_REPORT")
        report = LabReport.objects.create(
            order=order, facility=order.facility, sequence=series, number=f"LR-{order.facility_id}-{series:08d}",
            created_by=request.user, updated_by=request.user,
        )
        _audit(request, report, "prepared")
        number = 1
    else:
        current = eligibility(report.versions.all()).first()
        if current and current.eligible:
            raise OrderConflict("A current report version already exists.")
        number = current.number + 1 if current else 1
    now = timezone.now()
    version = LabReportVersion.objects.create(
        report=report, number=number, template=report_snapshot.TEMPLATE,
        snapshot=report_snapshot.header(order, report, number, now), requested_by=request.user,
        expected_order_revision=expected_order_revision, idempotency_key=key,
        created_by=request.user, updated_by=request.user,
    )
    LabReportResult.objects.bulk_create([
        LabReportResult(
            version=version, result_set=result, ordered_test_id=result.ordered_test_id,
            verification=verify, authorization=authorize, snapshot=snapshot,
            created_by=request.user, updated_by=request.user,
        ) for result, verify, authorize, snapshot in entries
    ])
    version.sealed_at = now
    version.save(update_fields=["sealed_at", "updated_at"])
    _audit(request, report, "version_created", version=number, version_id=str(version.pk))
    return version, True


def lock_version(request, version_id, permission):
    scope = authorize_order(request, permission, lock=True, bench=True)
    rows = versions_in(scope)
    version = get_object_or_404(rows, pk=version_id)
    _existing(scope, version.report.order_id, lock=True)
    return scope, get_object_or_404(eligibility(rows.select_for_update(of=("self",))), pk=version_id)


def _finish(request, artifact, *, code="", integrity=None):
    artifact.finished_at = timezone.now()
    artifact.updated_by = request.user
    artifact.status = Status.FAILED if code else Status.READY
    artifact.failure_code = code
    if integrity:
        artifact.content_hash, artifact.size = integrity
    artifact.save(update_fields=["finished_at", "status", "failure_code", "content_hash", "size", "updated_by", "updated_at"])
    _audit(request, artifact.version.report, "generation_failed" if code else "generated",
           version=artifact.version.number, attempt=artifact.attempt, reason_code=code)
    return artifact


@transaction.atomic
def _reserve(request, version_id, expected_version, expected_attempt):
    _, version = lock_version(request, version_id, REPORT_PREPARE)
    key = _key(request)
    if version.number != expected_version or not version.eligible:
        raise OrderConflict("The sealed report version is no longer eligible.")
    prior = LabReportArtifact.objects.filter(requested_by=request.user, key=key).first()
    if prior:
        if prior.version_id != version.pk or prior.attempt != expected_attempt + 1:
            raise OrderConflict("This key was used for a different generation attempt.")
        return prior, False, None
    latest = version.artifacts.first()
    if expected_attempt != (latest.attempt if latest else 0):
        raise OrderConflict("The artifact attempt changed. Reload before retrying.")
    expired = None
    if latest and latest.status != Status.FAILED:
        if latest.status == Status.READY or latest.lease_until > timezone.now():
            raise OrderConflict("This version already has an active artifact.")
        expired = _finish(request, latest, code="lease_expired").pk
    artifact = LabReportArtifact.objects.create(
        version=version, attempt=expected_attempt + 1, requested_by=request.user, key=key,
        lease_until=timezone.now() + LEASE, created_by=request.user, updated_by=request.user,
    )
    return artifact, True, expired


@transaction.atomic
def _failed(request, artifact, code):
    # Worker-owned cleanup can close its prior reservation even if requester authority has just changed.
    LabOrder.objects.select_for_update().get(pk=artifact.version.report.order_id)
    saved = LabReportArtifact.objects.select_for_update().get(pk=artifact.pk)
    if saved.status == Status.PENDING:
        return _finish(request, saved, code=code)
    return saved


@transaction.atomic
def _finalize(request, artifact, integrity):
    _, version = lock_version(request, artifact.version_id, REPORT_PREPARE)
    saved = LabReportArtifact.objects.select_for_update().get(pk=artifact.pk)
    if saved.status != Status.PENDING:
        return saved
    if not version.eligible:
        return _finish(request, saved, code="version_ineligible")
    if timezone.now() >= saved.lease_until:
        return _finish(request, saved, code="lease_expired")
    return _finish(request, saved, integrity=integrity)


def _discard(artifact_id):
    try:
        report_storage.discard(artifact_id)
    except report_storage.ArtifactStorageError:
        # Failed reservations remain available for deterministic cleanup.
        return


def generate(request, version_id, expected_version, expected_attempt):
    from .report_pdf import render

    artifact, owned, expired = _reserve(request, version_id, expected_version, expected_attempt)
    if expired:
        _discard(expired)
    if not owned:
        return artifact
    try:
        data = render(artifact.version.snapshot, list(artifact.version.manifest.values_list("snapshot", flat=True)))
    except Exception:
        # Rendering errors may contain snapshot values. Persist only the stable failure code.
        return _failed(request, artifact, "render_failed")
    try:
        integrity = report_storage.write(artifact.pk, data)
    except report_storage.ArtifactStorageError:
        failed = _failed(request, artifact, "storage_failed")
        _discard(artifact.pk)
        return failed
    try:
        saved = _finalize(request, artifact, integrity)
    except (PermissionDenied, Http404):
        _failed(request, artifact, "version_ineligible")
        _discard(artifact.pk)
        raise
    if saved.status != Status.READY:
        _discard(artifact.pk)
    return saved


@transaction.atomic
def download(request, version_id):
    _, version = lock_version(request, version_id, REPORT_INTERNAL_READ)
    from .publication_selectors import ordinary_access

    if not ordinary_access(version):
        raise OrderConflict("This report version is not eligible for ordinary access.")
    artifact = get_object_or_404(version.artifacts.filter(status=Status.READY))
    try:
        data = report_storage.read(artifact.pk, artifact.content_hash, artifact.size)
    except report_storage.ArtifactStorageError:
        raise OrderConflict("The report artifact is unavailable or failed its integrity check.") from None
    _audit(request, version.report, "pdf_downloaded", version=version.number, attempt=artifact.attempt)
    return data, f"{version.report.number}-v{version.number}.pdf"


def invalidate_reports(request, result, event):
    from .publication_services import record_invalidation

    rows = LabReportVersion.objects.filter(
        manifest__result_set=result, invalidated_by__isnull=True,
    ).select_related("report__facility").order_by("pk")
    for version in rows:
        version.invalidated_by = event
        version.updated_by = request.user
        version.save(update_fields=["invalidated_by", "updated_by", "updated_at"])
        record_invalidation(request, version, event)
        _audit(request, version.report, "eligibility_invalidated", version=version.number, event_id=str(event.pk))
