"""Scoped review queues and decision availability for sealed result snapshots."""
from django.db import models
from django.db.models import Exists, F, Func, OuterRef, Q
from django.db.models.functions import Cast
from rest_framework.exceptions import PermissionDenied

from apps.core.models import SecurityAuditEvent

from .models import LabObservation, LabResultSet, LabReviewDecision
from .order_access import RESULT_AUTHORIZE, RESULT_VERIFY, authorize_order
from .result_selectors import bench_items

State = LabResultSet.State
Action = LabReviewDecision.Action
Reference = LabObservation.ReferenceStatus

STATUS_FILTERS = (State.SUBMITTED, State.VERIFIED, State.AUTHORIZED, State.RETURNED, "invalidated")
BLOCKER_CODES = (
    "specimen_invalidated", "superseded", "not_pending_review", "specimen_or_result_integrity",
    "missing_reference", "ambiguous_reference", "unavailable_observation", "result_contributor", "independent_verifier",
    "reporting_pathologist",
)


def review_scopes(request):
    scopes = {}
    for permission in (RESULT_VERIFY, RESULT_AUTHORIZE):
        try:
            scopes[permission] = authorize_order(request, permission, bench=True)
        except PermissionDenied:
            continue
    return scopes


def scoped_results(scope):
    return LabResultSet.objects.filter(ordered_test__in=bench_items(scope))


def review_facts(rows, actor_id):
    observed = LabObservation.objects.filter(result_set_id=OuterRef("pk"), generation=OuterRef("revision"))
    audits = SecurityAuditEvent.objects.filter(
        actor_id=actor_id, facility_id=OuterRef("ordered_test__order__facility_id"),
        action="laboratory.result.updated", result="success", resource_type="laboratory.labresultset",
        resource_id=Cast(OuterRef("pk"), output_field=models.CharField()),
    )
    from apps.microbiology.models import HistologyFinding
    return rows.annotate(
        actor_reported=Exists(HistologyFinding.objects.filter(
            result_set_id=OuterRef("pk"), generation=OuterRef("revision"), reported_by__staff__user_id=actor_id)),
        integrity=Func(F("pk"), function="laboratory_review_integrity", output_field=models.BooleanField()),
        has_newer=Exists(LabResultSet.objects.filter(ordered_test_id=OuterRef("ordered_test_id"), number__gt=OuterRef("number"))),
        has_missing_reference=Exists(observed.filter(reference_status=Reference.MISSING)),
        has_ambiguous_reference=Exists(observed.filter(reference_status=Reference.AMBIGUOUS)),
        has_unavailable_observation=Exists(observed.filter(availability=LabObservation.Availability.UNAVAILABLE)),
        has_actor_edit=Exists(audits) | Exists(LabObservation.objects.filter(result_set_id=OuterRef("pk"), created_by_id=actor_id)),
        actor_verified=Exists(LabReviewDecision.objects.filter(
            result_set_id=OuterRef("pk"), action=Action.VERIFY, reviewer_id=actor_id,
        )),
    )


def review_availability(row, actor_id, permissions):
    if row.invalidated_by_id:
        return [], ["specimen_invalidated"]
    if row.has_newer:
        return [], ["superseded"]
    if row.state not in (State.SUBMITTED, State.VERIFIED):
        return [], ["not_pending_review"]
    if not row.integrity:
        return [], ["specimen_or_result_integrity"]

    blockers = []
    if row.has_missing_reference:
        blockers.append("missing_reference")
    if row.has_ambiguous_reference:
        blockers.append("ambiguous_reference")
    if row.has_unavailable_observation:
        blockers.append("unavailable_observation")
    if actor_id in (row.entered_by_id, row.submitted_by_id) or row.has_actor_edit:
        return [], [*blockers, "result_contributor"]
    if row.actor_verified:
        return [], [*blockers, "independent_verifier"]
    if row.actor_reported:
        return [], [*blockers, "reporting_pathologist"]

    if row.state == State.SUBMITTED and RESULT_VERIFY in permissions:
        return [Action.VERIFY, Action.RETURN], blockers
    if row.state == State.VERIFIED and RESULT_AUTHORIZE in permissions:
        return ([Action.RETURN] if blockers else [Action.AUTHORIZE, Action.RETURN]), blockers
    return [], blockers


def review_queue(scope, filters):
    rows = scoped_results(scope).select_related("ordered_test__order", "ordered_test__test_version__test")
    fields = {
        "accession": "ordered_test__order__accession",
        "performing_department_id": "ordered_test__order__performing_department_id",
        "submitted_from": "submitted_at__date__gte",
        "submitted_through": "submitted_at__date__lte",
    }
    rows = rows.filter(**{fields[name]: filters[name] for name in fields.keys() & filters.keys()})
    state = filters.get("status")
    if state == "invalidated":
        rows = rows.filter(invalidated_by__isnull=False, submitted_at__isnull=False)
    elif state:
        rows = rows.filter(state=state, invalidated_by__isnull=True)
    else:
        rows = rows.filter(Q(state=State.SUBMITTED) | Q(state=State.VERIFIED), invalidated_by__isnull=True)
    return rows.order_by("-ordered_test__order__priority", "submitted_at", "id")
