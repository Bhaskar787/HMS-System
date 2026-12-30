"""Scope and display synthetic critical alerts without observation values."""
from django.db.models import BigIntegerField, Case, CharField, Exists, IntegerField, OuterRef, Q, Subquery, Value, When
from django.db.models.functions import Coalesce
from rest_framework.exceptions import PermissionDenied, ValidationError

from .models import LabCriticalEvent, LabCriticalNotification
from .order_access import CRITICAL_ACK, CRITICAL_NOTIFY, authorize_order

Kind = LabCriticalEvent.Kind
Assessment = LabCriticalNotification.Assessment
OUTCOMES = (Kind.COMMUNICATED, Kind.FAILED, Kind.RECIPIENT_UNRESOLVED)
STATUSES = (
    "assessment_unresolved", "communication_pending", "communication_failed", "recipient_unresolved",
    "acknowledgment_pending", "acknowledged", "returned", "superseded", "invalidated", "within_limits",
    "correction_review_required",
)


def read_scope(request):
    audience = request.query_params.get("audience")
    if audience not in (None, "laboratory", "recipient"):
        raise ValidationError({"audience": "Select laboratory or recipient."})
    if audience == "recipient":
        return authorize_order(request, CRITICAL_ACK), True
    try:
        return authorize_order(request, CRITICAL_NOTIFY, bench=True), False
    except PermissionDenied:
        if audience == "laboratory":
            raise
    return authorize_order(request, CRITICAL_ACK), True


def visible(scope, inbox):
    rows = LabCriticalNotification.objects.filter(order__in=scope.orders())
    if inbox:
        delivered = LabCriticalEvent.objects.filter(
            notification_id=OuterRef("pk"), kind=Kind.COMMUNICATED, recipient=scope.practitioner,
        )
        rows = rows.filter(Exists(delivered), order__placed_by_id=scope.practitioner.staff.user_id)
    return rows


def notification_state(rows):
    events = LabCriticalEvent.objects.filter(notification_id=OuterRef("pk")).order_by("-sequence")
    attempts = events.filter(kind__in=OUTCOMES)
    delivered = events.filter(kind=Kind.COMMUNICATED)
    acknowledged = events.filter(kind=Kind.ACKNOWLEDGED)
    correction = LabCriticalEvent.objects.filter(notification_id=OuterRef("predecessor_id"), kind=Kind.COMMUNICATED)
    return rows.select_related("order", "result_set").annotate(
        sequence=Coalesce(Subquery(events.values("sequence")[:1]), Value(0), output_field=IntegerField()),
        communication_outcome=Subquery(attempts.values("kind")[:1]),
        communication_at=Subquery(attempts.values("created_at")[:1]),
        communication_actor_id=Subquery(attempts.values("actor_id")[:1]),
        acknowledgment_at=Subquery(acknowledged.values("created_at")[:1]),
        acknowledgment_actor_id=Subquery(acknowledged.values("actor_id")[:1]),
        responsible_clinician_id=Coalesce(
            Subquery(delivered.values("recipient_id")[:1]), "recipient_id", output_field=BigIntegerField(),
        ),
        correction_review_required=Exists(correction),
    ).annotate(
        status=Case(
            When(Exists(events.filter(kind=Kind.INVALIDATED)), then=Value("invalidated")),
            When(Exists(events.filter(kind=Kind.SUPERSEDED)), then=Value("superseded")),
            When(Exists(events.filter(kind=Kind.RETURNED)), then=Value("returned")),
            When(assessment=Assessment.WITHIN, correction_review_required=True, then=Value("correction_review_required")),
            When(assessment=Assessment.WITHIN, then=Value("within_limits")),
            When(~Q(assessment=Assessment.MATCHED), then=Value("assessment_unresolved")),
            When(Exists(acknowledged), then=Value("acknowledged")),
            When(Exists(delivered), then=Value("acknowledgment_pending")),
            When(communication_outcome=Kind.FAILED, then=Value("communication_failed")),
            When(Q(communication_outcome=Kind.RECIPIENT_UNRESOLVED) | Q(responsible_clinician_id=None),
                 then=Value("recipient_unresolved")),
            default=Value("communication_pending"), output_field=CharField(),
        ),
    )


def available_actions(notification, inbox):
    if notification.result_set.state != notification.result_set.State.AUTHORIZED or notification.result_set.invalidated_by_id:
        return []
    if inbox:
        return ["acknowledge"] if notification.status == "acknowledgment_pending" else []
    if notification.status in {"communication_pending", "communication_failed", "recipient_unresolved"}:
        return ["communicate"]
    return []


def worklist(rows, filters):
    fields = {
        "facility_code": "order__facility__code", "performing_department_id": "department_id",
        "status": "status", "created_from": "created_at__date__gte", "created_through": "created_at__date__lte",
        "accession": "order__accession", "recipient_id": "responsible_clinician_id", "outcome": "communication_outcome",
    }
    rows = rows.filter(**{fields[name]: filters[name] for name in fields.keys() & filters.keys()})
    if "status" not in filters:
        rows = rows.exclude(status="within_limits")
    return rows
