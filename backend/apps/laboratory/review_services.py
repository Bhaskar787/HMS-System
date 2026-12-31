"""Decide exact sealed result revisions under the shared order lock."""
from django.db import transaction
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.lifecycle import (
    LifecycleConflict, LifecyclePolicy, consume_lifecycle_confirmation, issue_lifecycle_confirmation,
)
from apps.identity.models import PractitionerProfile
from apps.platform_ops.outbox import emit_event

from .models import LabResultSet, LabReviewDecision
from .order_access import RESULT_AUTHORIZE, RESULT_VERIFY
from .order_services import COMMAND_KEY, OrderConflict
from .result_services import _audit, lock_result
from .review_selectors import review_availability, review_facts

State = LabResultSet.State
Action = LabReviewDecision.Action
Role = LabReviewDecision.Role


def _permission(action, review_version):
    if action == Action.AUTHORIZE or (action == Action.RETURN and review_version == 1):
        return RESULT_AUTHORIZE
    return RESULT_VERIFY


def _require_action(request, row, action, permission, revision, review_version):
    if row.revision != revision or row.review_version != review_version:
        raise OrderConflict("The sealed result or review version is no longer current.")
    if not row.integrity or row.state not in (State.SUBMITTED, State.VERIFIED):
        raise OrderConflict("This result is no longer eligible for review.")
    actions, blockers = review_availability(row, request.user.pk, {permission})
    if {"result_contributor", "independent_verifier", "reporting_pathologist"} & set(blockers):
        raise PermissionDenied("Independent result review is required.")
    if action not in actions:
        raise OrderConflict("This action is unavailable for the current result review state.")


def _confirmation_policy(scope):
    def inspect(row, facility, department):
        return {
            "state": row.state, "number": row.number, "revision": row.revision, "review_version": row.review_version,
            "invalidated_by": str(row.invalidated_by_id or ""), "department_id": department.pk,
            "dependencies": [], "blockers": [],
        }

    def authorize(request, row, facility, department):
        if not scope.orders().filter(pk=row.ordered_test.order_id).exists():
            raise PermissionDenied("The sealed result is unavailable in this scope.")

    return LifecyclePolicy(
        model=LabResultSet, permission=RESULT_AUTHORIZE, authorize=authorize, inspect_locked=inspect,
        audit_action="laboratory.result.authorize", scope_resolver=lambda request, row: (scope.facility, scope.department),
    )


@transaction.atomic
def preview_authorization(request, result_id, expected_revision, expected_review_version):
    scope, _, _, locked = lock_result(request, result_id, RESULT_AUTHORIZE)
    row = review_facts(LabResultSet.objects.filter(pk=locked.pk), request.user.pk).get()
    _require_action(request, row, Action.AUTHORIZE, RESULT_AUTHORIZE, expected_revision, expected_review_version)
    receipt = issue_lifecycle_confirmation(request, policy=_confirmation_policy(scope), resource_id=row.pk)
    return {"confirmation": receipt["confirmation"], "expected_revision": row.revision,
            "expected_review_version": row.review_version}


@transaction.atomic
def decide(request, result_id, action, *, expected_revision, expected_review_version, reason="", confirmation=""):
    permission = _permission(action, expected_review_version)
    scope, order, _, locked = lock_result(request, result_id, permission)
    key = request.headers.get("Idempotency-Key", "")
    if not COMMAND_KEY.fullmatch(key):
        raise ValidationError({"idempotency_key": "A valid Idempotency-Key header is required."})
    prior = LabReviewDecision.objects.filter(facility=scope.facility, reviewer=request.user, idempotency_key=key).first()
    if prior:
        if (prior.result_set_id != locked.pk or prior.action != action or prior.reason != reason
                or prior.sealed_revision != expected_revision or prior.sequence != expected_review_version + 1):
            raise OrderConflict("This idempotency key was used for a different review decision.")
        return prior

    row = review_facts(LabResultSet.objects.filter(pk=locked.pk), request.user.pk).get()
    _require_action(request, row, action, permission, expected_revision, expected_review_version)
    if action == Action.AUTHORIZE:
        try:
            consume_lifecycle_confirmation(request, policy=_confirmation_policy(scope), resource_id=row.pk,
                                           token=confirmation)
        except LifecycleConflict as exc:
            raise OrderConflict("A current authorization confirmation is required.") from exc
    reviewer = request.user
    decision = LabReviewDecision.objects.create(
        result_set=row, result_number=row.number, sealed_revision=row.revision, sequence=row.review_version + 1,
        action=action, reviewer=reviewer, practitioner=PractitionerProfile.objects.get(staff__user=reviewer),
        professional_role=Role.PATHOLOGIST if permission == RESULT_AUTHORIZE else Role.TECHNOLOGIST,
        facility=scope.facility, department=scope.department, reason=reason, idempotency_key=key,
        created_by=reviewer, updated_by=reviewer,
    )
    if action == Action.VERIFY:
        from .critical_services import assess_result

        assess_result(request, order, row)
    elif action == Action.RETURN:
        from .critical_services import record_validity
        from .models import LabCriticalEvent

        record_validity(request, row, LabCriticalEvent.Kind.RETURNED, review_decision=decision)
    audit_actions = {Action.VERIFY: "verified", Action.AUTHORIZE: "authorized", Action.RETURN: "returned"}
    _audit(request, order, row, audit_actions[action], decision_id=str(decision.pk), number=row.number,
           revision=row.revision, review_version=decision.sequence, reason_code=reason)
    if action == Action.AUTHORIZE:
        emit_event(facility=scope.facility, event_type="result.authorised", aggregate_type="lab_result_set", aggregate_id=row.pk, payload={"order_id": str(order.pk), "number": row.number, "revision": row.revision})
    return decision
