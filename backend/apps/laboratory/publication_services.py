"""Order-locked synthetic report lifecycle decisions."""
from django.db import transaction
from rest_framework.exceptions import NotFound, ValidationError

from apps.core.lifecycle import (
    LifecycleConflict, LifecyclePolicy, consume_lifecycle_confirmation, issue_lifecycle_confirmation,
)

from . import report_storage
from .models import LabReportArtifact, LabReportPublication, LabReportVersion
from .order_access import REPORT_AMEND, REPORT_DISCLOSE, REPORT_ISSUE
from .order_services import OrderConflict
from .publication_selectors import changed_manifest, facts
from .report_services import _audit, _key, eligibility, lock_version

Action = LabReportPublication.Action
Reason = LabReportPublication.Reason
PERMISSIONS = {Action.ISSUE: REPORT_ISSUE, Action.DISCLOSE: REPORT_DISCLOSE,
               Action.AMEND: REPORT_AMEND, Action.WITHDRAW: REPORT_AMEND}
REASONS = {
    Action.ISSUE: (Reason.ISSUE,), Action.DISCLOSE: (Reason.DISCLOSE,), Action.AMEND: (Reason.CORRECTION,),
    Action.WITHDRAW: (Reason.SAFETY, Reason.IDENTITY),
}


def _append(request, version, action, *, sequence, reason="", key=None, **links):
    event = LabReportPublication.objects.create(
        report=version.report, version=version, sequence=sequence, action=action, reason=reason,
        idempotency_key=key, actor=request.user, created_by=request.user, updated_by=request.user, **links,
    )
    _audit(request, version.report, f"lifecycle_{action}", version=version.number, sequence=event.sequence,
           decision_id=str(event.pk), reason_code=reason)
    return event


def record_invalidation(request, version, specimen_event):
    previous = version.report.publications.first()
    return _append(request, version, Action.INVALIDATE, sequence=1 + (previous.sequence if previous else 0),
                   specimen_event=specimen_event)


def _facts(version):
    return facts(eligibility(LabReportVersion.objects.filter(pk=version.pk))).select_related("report__facility").get()


def _version_matches(row, expected_version, expected_sequence):
    if row.number != expected_version or row.lifecycle_sequence != expected_sequence:
        raise OrderConflict("The report version or lifecycle sequence is stale.")


def _withdrawable(row):
    if row.last_issue_id != row.pk or row.was_withdrawn:
        raise OrderConflict("Only the latest issued report may be withdrawn once.")


def _confirmation_policy(scope, reason):
    def inspect(row, facility, department):
        current = _facts(row)
        return {"number": current.number, "sequence": current.lifecycle_sequence, "reason": reason,
                "withdrawn": current.was_withdrawn, "invalidated": str(current.invalidated_by_id or ""),
                "department_id": department.pk, "dependencies": [], "blockers": []}

    def authorize(request, row, facility, department):
        if not scope.orders().filter(pk=row.report.order_id).exists():
            raise NotFound()

    return LifecyclePolicy(model=LabReportVersion, permission=REPORT_AMEND, authorize=authorize, inspect_locked=inspect,
                           audit_action="laboratory.report.withdraw",
                           scope_resolver=lambda request, row: (scope.facility, scope.department))


@transaction.atomic
def preview_withdrawal(request, version_id, expected_version, expected_sequence, reason):
    scope, version = lock_version(request, version_id, REPORT_AMEND)
    row = _facts(version)
    _version_matches(row, expected_version, expected_sequence)
    _withdrawable(row)
    receipt = issue_lifecycle_confirmation(request, policy=_confirmation_policy(scope, reason), resource_id=row.pk)
    return {"expected_version": row.number, "expected_sequence": row.lifecycle_sequence, "reason": reason,
            "confirmation": receipt["confirmation"]}


def _ready_artifact(row):
    if not row.ordinary_eligible:
        raise OrderConflict("The current report is not eligible for issuance or clearance.")
    if row.critical_blocker:
        raise OrderConflict("Critical result obligations remain unresolved.")
    artifact = row.artifacts.filter(status=LabReportArtifact.Status.READY).first()
    if not artifact:
        raise OrderConflict("The report requires a ready artifact.")
    try:
        report_storage.read(artifact.pk, artifact.content_hash, artifact.size)
    except report_storage.ArtifactStorageError:
        raise OrderConflict("The report artifact is unavailable or failed its integrity check.") from None
    return artifact


@transaction.atomic
def decide(request, version_id, action, *, expected_version, expected_sequence, reason, report_id=None, confirmation=""):
    if reason not in REASONS[action]:
        raise ValidationError({"reason": "Select an approved synthetic reason code."})
    scope, version = lock_version(request, version_id, PERMISSIONS[action])
    if report_id is not None and report_id != version.report_id:
        raise NotFound()
    key = _key(request)
    existing = LabReportPublication.objects.filter(actor=request.user, idempotency_key=key).first()
    if existing:
        if (existing.version_id != version.pk or existing.action != action or existing.reason != reason
                or existing.sequence != expected_sequence + 1 or version.number != expected_version):
            raise OrderConflict("This key was used for a different report lifecycle decision.")
        return existing

    row = _facts(version)
    _version_matches(row, expected_version, expected_sequence)
    links = {}
    if action == Action.WITHDRAW:
        _withdrawable(row)
        try:
            consume_lifecycle_confirmation(request, policy=_confirmation_policy(scope, reason),
                                           resource_id=row.pk, token=confirmation)
        except LifecycleConflict as exc:
            raise OrderConflict("A current withdrawal confirmation is required.") from exc
    elif action == Action.AMEND:
        if (not row.eligible or not row.last_issue_id or row.was_issued or row.was_amended
                or not changed_manifest(row, row.last_issue_id)):
            raise OrderConflict("An amendment requires a fresh sealed version with new authorized results.")
        links["previous_version_id"] = row.last_issue_id
    elif action == Action.ISSUE:
        if row.was_issued or (row.last_issue_id and row.amendment_predecessor != row.last_issue_id):
            raise OrderConflict("This version is already issued or needs a registered amendment.")
        links.update(artifact=_ready_artifact(row), previous_version_id=row.last_issue_id)
    else:
        if row.last_issue_id != row.pk or row.was_cleared:
            raise OrderConflict("Disclosure clearance requires the exact current issue.")
        artifact = _ready_artifact(row)
        if not row.publications.filter(action=Action.ISSUE, artifact=artifact).exists():
            raise OrderConflict("The artifact does not match the issued version.")
        links["artifact"] = artifact
    return _append(request, row, action, sequence=expected_sequence + 1, reason=reason, key=key, **links)
