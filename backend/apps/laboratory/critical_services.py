"""Transactional synthetic assessment, communication, and recipient acknowledgment."""
from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import record_security_event
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.platform_ops.outbox import emit_event

from .critical_selectors import available_actions, notification_state, visible
from .models import LabCriticalEvent, LabCriticalNotification, LabObservation, LabObservationSample, LabParameter, LabReferenceRule
from .order_access import (
    CLINICAL_READ, CRITICAL_ACK, CRITICAL_NOTIFY, OrderScope, _assignment_authority, authorize_order,
)
from .order_services import COMMAND_KEY, OrderConflict
from .result_services import _reference, lock_result
from .review_selectors import review_facts

Assessment = LabCriticalNotification.Assessment
Basis = LabCriticalNotification.Basis
Kind = LabCriticalEvent.Kind
Reference = LabObservation.ReferenceStatus
Values = LabParameter.ValueType


def _audit(request, notification, action, **metadata):
    record_security_event(
        request=request, actor=request.user, facility=notification.facility,
        action=f"laboratory.critical.{action}", result="success", resource_type="laboratory.labcriticalnotification",
        resource_id=notification.pk, metadata=metadata,
    )


def eligible_recipient(order, *, lock=False):
    """The placed-by Doctor is the only synthetic treatment relationship."""
    queryset = PractitionerProfile.objects.select_related("staff__user")
    if lock:
        queryset = queryset.select_for_update(nowait=True, of=("self", "staff", "staff__user"), no_key=True)
    profile = queryset.filter(
        pk=order.ordering_practitioner_id, staff__user_id=order.placed_by_id,
        staff__user__is_active=True, staff__facility_id=order.facility_id, staff__status=StaffProfile.Status.ACTIVE,
        council=PractitionerProfile.Council.NMC,
    ).first()
    if (not profile or not profile.registration_no.strip()
            or (profile.valid_until and profile.valid_until < timezone.localdate())):
        return None
    try:
        wide = _assignment_authority(
            profile.staff.user, order.facility, order.requesting_department, ("Doctor",),
            {CLINICAL_READ, CRITICAL_ACK}, lock=lock,
        )
    except PermissionDenied:
        return None
    scope = OrderScope(order.facility, order.requesting_department, profile, wide)
    return profile if scope.orders().filter(pk=order.pk).exists() else None


def assess_observation(observation, assignments, rules):
    parameter = observation.parameter
    if (observation.availability != LabObservation.Availability.OBSERVED or not assignments
            or parameter.value_type != observation.value_type or observation.unit_id != parameter.unit_id
            or observation.value_type not in (Values.DECIMAL, Values.CODED)):
        return Assessment.UNAVAILABLE, Basis.CONTEXT, None
    status, rule_id = _reference(parameter, assignments, rules.values())
    if status == Reference.AMBIGUOUS:
        return Assessment.AMBIGUOUS, Basis.MULTIPLE, None
    if status == Reference.MISSING:
        return Assessment.UNAVAILABLE, Basis.NO_RULE, None

    rule = rules[rule_id]
    if observation.value_type == Values.DECIMAL:
        value = observation.numeric_value
        below = rule.lower is not None and (value < rule.lower or (value == rule.lower and not rule.lower_inclusive))
        above = rule.upper is not None and (value > rule.upper or (value == rule.upper and not rule.upper_inclusive))
        matched = below or above
    else:
        matched = observation.coded_value in rule.coded_values
    return (Assessment.MATCHED if matched else Assessment.WITHIN), Basis.MATCHED_RULE, rule_id


def assess_result(request, order, result):
    """Called with the shared order/result locks after verification or a legacy assessment request."""
    existing = set(result.critical_notifications.values_list("observation_id", flat=True))
    observations = list(result.observations.filter(generation=result.revision).exclude(pk__in=existing)
                        .select_related("parameter").prefetch_related(Prefetch(
                            "sample_links", queryset=LabObservationSample.objects.select_related(
                                "assignment__specimen", "assignment__requirement"),
                        )))
    if not observations:
        return 0
    rules = {rule.pk: rule for rule in result.test_version.reference_rules.filter(
        kind=LabReferenceRule.Kind.CRITICAL, approved_at__isnull=False, approved_by__isnull=False,
    )}
    preceding = {}
    if result.supersedes_id:
        preceding = dict(LabCriticalNotification.objects.filter(result_set_id=result.supersedes_id)
                         .values_list("observation__parameter_id", "pk"))
    recipient = eligible_recipient(order)
    for observation in observations:
        assessment, basis, rule_id = assess_observation(
            observation, [link.assignment for link in observation.sample_links.all()], rules,
        )
        notification = LabCriticalNotification.objects.create(
            facility=order.facility, department=order.performing_department, order=order,
            ordered_test_id=result.ordered_test_id, result_set=result, observation=observation,
            rule_id=rule_id, recipient=recipient if assessment == Assessment.MATCHED else None,
            predecessor_id=preceding.get(observation.parameter_id), sealed_revision=result.revision,
            assessment=assessment, basis=basis, created_by=request.user, updated_by=request.user,
        )
        _audit(request, notification, "created", revision=result.revision)
        if assessment == Assessment.MATCHED:
            emit_event(facility=order.facility, event_type="result.critical", aggregate_type="lab_critical_notification", aggregate_id=notification.pk, payload={"order_id": str(order.pk), "result_set_id": str(result.pk), "parameter_id": str(observation.parameter_id)})
    return len(observations)


@transaction.atomic
def assess_legacy_result(request, result_id, expected_revision, expected_review_version):
    _, order, _, result = lock_result(request, result_id, CRITICAL_NOTIFY)
    sealed = review_facts(type(result).objects.filter(pk=result.pk), request.user.pk).get()
    if (sealed.revision != expected_revision or sealed.review_version != expected_review_version
            or not sealed.integrity or sealed.state not in (sealed.State.VERIFIED, sealed.State.AUTHORIZED)):
        raise OrderConflict("The independently reviewed result is no longer eligible for assessment.")
    return {"created": assess_result(request, order, sealed)}


def _append(request, notification, kind, *, key=None, scenario="", recipient=None, **references):
    event = LabCriticalEvent.objects.create(
        notification=notification, kind=kind, sequence=notification.sequence + 1, actor=request.user, recipient=recipient,
        idempotency_key=key, scenario=scenario, created_by=request.user, updated_by=request.user, **references,
    )
    return event


def record_validity(request, result, kind, **references):
    rows = notification_state(result.critical_notifications.all()).order_by("pk")
    for notification in rows:
        event = _append(request, notification, kind, **references)
        _audit(request, notification, kind, sequence=event.sequence, revision=result.revision)


def _lock_notification(request, notification_id, inbox):
    permission = CRITICAL_ACK if inbox else CRITICAL_NOTIFY
    scope = authorize_order(request, permission, bench=not inbox)
    notification = get_object_or_404(visible(scope, inbox), pk=notification_id)
    scope, order, _, result = lock_result(request, notification.result_set_id, permission, bench=not inbox)
    rows = notification_state(visible(scope, inbox).select_for_update(of=("self",)))
    return order, result, get_object_or_404(rows, pk=notification_id)


def _existing_command(request, notification, expected_sequence, expected_revision, action, scenario):
    key = request.headers.get("Idempotency-Key", "")
    if not COMMAND_KEY.fullmatch(key):
        raise ValidationError({"idempotency_key": "A valid Idempotency-Key header is required."})
    prior = LabCriticalEvent.objects.filter(actor=request.user, idempotency_key=key).first()
    if prior and (
        prior.notification_id != notification.pk or prior.sequence != expected_sequence + 1
        or notification.sealed_revision != expected_revision or (prior.kind == Kind.ACKNOWLEDGED) != (action == "acknowledge")
        or prior.scenario != scenario
    ):
        raise OrderConflict("This idempotency key was used for a different critical notification command.")
    return key, prior


def _require_current(notification, result, expected_sequence, expected_revision, action):
    if (notification.sequence != expected_sequence or notification.sealed_revision != expected_revision
            or action not in available_actions(notification, action == "acknowledge")
            or result.revision != notification.sealed_revision):
        raise OrderConflict("The critical notification or result revision is no longer actionable.")


def synthetic_in_app_outcome(scenario):
    """A local transaction records a simulation outcome. No message or transport is invoked."""
    return Kind.COMMUNICATED if scenario == "delivered" else Kind.FAILED


@transaction.atomic
def communicate(request, notification_id, expected_sequence, expected_revision, scenario):
    order, result, notification = _lock_notification(request, notification_id, inbox=False)
    key, prior = _existing_command(request, notification, expected_sequence, expected_revision, "communicate", scenario)
    if prior:
        return prior
    _require_current(notification, result, expected_sequence, expected_revision, "communicate")
    recipient = eligible_recipient(order, lock=True)
    kind = synthetic_in_app_outcome(scenario) if recipient else Kind.RECIPIENT_UNRESOLVED
    event = _append(request, notification, kind, key=key, scenario=scenario, recipient=recipient)
    _audit(request, notification, "communication_attempt", sequence=event.sequence, channel="synthetic_in_app")
    _audit(request, notification, kind, sequence=event.sequence, channel="synthetic_in_app")
    return event


@transaction.atomic
def acknowledge(request, notification_id, expected_sequence, expected_revision):
    order, result, notification = _lock_notification(request, notification_id, inbox=True)
    key, prior = _existing_command(request, notification, expected_sequence, expected_revision, "acknowledge", "")
    if prior:
        return prior
    _require_current(notification, result, expected_sequence, expected_revision, "acknowledge")
    recipient = eligible_recipient(order, lock=True)
    if (not recipient or recipient.pk != notification.responsible_clinician_id or recipient.staff.user_id != request.user.pk):
        raise PermissionDenied("This notification is not assigned to the current eligible recipient.")
    event = _append(request, notification, Kind.ACKNOWLEDGED, key=key, recipient=recipient)
    _audit(request, notification, Kind.ACKNOWLEDGED, sequence=event.sequence, revision=result.revision)
    return event
