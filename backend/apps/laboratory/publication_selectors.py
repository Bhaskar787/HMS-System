"""Synthetic release projections over the immutable publication ledger."""
from django.db.models import BooleanField, Case, CharField, Exists, F, Func, IntegerField, OuterRef, Q, Subquery, UUIDField, Value, When
from django.db.models.functions import Coalesce

from .models import LabReportArtifact, LabReportPublication, LabReportResult
from .order_access import REPORT_AMEND, REPORT_DISCLOSE, REPORT_ISSUE

Action = LabReportPublication.Action
BLOCKERS = (
    "version_ineligible", "version_withdrawn", "version_superseded", "artifact_not_ready",
    "critical_assessment_unresolved", "critical_acknowledgment_pending", "critical_correction_pending",
    "amendment_required",
)


def facts(rows):
    events = LabReportPublication.objects.filter(version_id=OuterRef("pk"))
    report_events = LabReportPublication.objects.filter(report_id=OuterRef("report_id")).order_by("-sequence")
    amended = events.filter(action=Action.AMEND)
    return rows.annotate(
        lifecycle_sequence=Coalesce(Subquery(report_events.values("sequence")[:1]), Value(0), output_field=IntegerField()),
        last_issue_id=Func(F("report_id"), function="laboratory_publication_last_issue", output_field=UUIDField()),
        critical_blocker=Func(F("pk"), function="laboratory_publication_blocker", output_field=CharField()),
        was_issued=Exists(events.filter(action=Action.ISSUE)),
        was_withdrawn=Exists(events.filter(action=Action.WITHDRAW)),
        was_cleared=Exists(events.filter(action=Action.DISCLOSE)),
        was_amended=Exists(amended),
        amendment_predecessor=Subquery(amended.values("previous_version_id")[:1]),
        artifact_ready=Exists(LabReportArtifact.objects.filter(version_id=OuterRef("pk"), status="ready")),
    ).annotate(
        ordinary_eligible=Case(When(Q(eligible=True, was_withdrawn=False), then=Value(True)),
                               default=Value(False), output_field=BooleanField()),
    )


def ordinary_access(version):
    return version.eligible and not version.publications.filter(action=Action.WITHDRAW).exists()


def changed_manifest(version, previous_version_id):
    prior = LabReportResult.objects.filter(version_id=previous_version_id, ordered_test_id=OuterRef("ordered_test_id"),
                                          result_set_id=OuterRef("result_set_id"))
    return version.manifest.filter(~Exists(prior)).exists()


def lifecycle_data(version, permissions):
    state = "prepared"
    if version.was_withdrawn:
        state = "withdrawn"
    elif version.was_issued and version.last_issue_id != version.pk:
        state = "superseded"
    elif version.invalidated_by_id:
        state = "invalidated"
    elif version.was_issued:
        state = "issued"
    elif version.was_amended:
        state = "amendment_registered"

    blockers = []
    actions = []
    if not version.eligible:
        blockers.append("version_ineligible")
    if state in {"withdrawn", "superseded"}:
        blockers.append(f"version_{state}")
    if not version.artifact_ready:
        blockers.append("artifact_not_ready")
    if version.critical_blocker:
        blockers.append(version.critical_blocker)
    if not version.was_issued and version.last_issue_id and version.amendment_predecessor != version.last_issue_id:
        blockers.append("amendment_required")
    if version.last_issue_id == version.pk and not version.was_withdrawn and REPORT_AMEND in permissions:
        actions.append(Action.WITHDRAW)
    if (REPORT_AMEND in permissions and version.eligible and version.last_issue_id
            and not version.was_issued and not version.was_amended and changed_manifest(version, version.last_issue_id)):
        actions.append(Action.AMEND)
    if not blockers:
        if not version.was_issued and REPORT_ISSUE in permissions:
            actions.append(Action.ISSUE)
        if state == "issued" and not version.was_cleared and REPORT_DISCLOSE in permissions:
            actions.append(Action.DISCLOSE)
    return {
        "state": state, "sequence": version.lifecycle_sequence, "available_actions": actions, "blocking_reasons": blockers,
        "last_issued_version_id": version.last_issue_id,
        "disclosure_authorized": state == "issued" and version.was_cleared and not blockers,
    }
