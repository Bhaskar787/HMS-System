"""Scoped, bounded read-only views for the RBAC audit workspace."""
from datetime import datetime, time, timedelta

from django.core import signing
from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response

from apps.core.models import SecurityAuditEvent
from .access import facility_for_request
from .delegation import is_system_admin, management_scope
from .models import RolePermissionChange
from .role_admin_views import ADMIN_READ, _security_event_metadata


class AuditFilters(serializers.Serializer):
    page_size = serializers.ChoiceField(choices=["25", "50", "100"], default="25")
    sort = serializers.ChoiceField(choices=["newest", "oldest"], default="newest")
    cursor = serializers.CharField(required=False, max_length=2048)
    actor = serializers.CharField(required=False, max_length=150)
    module = serializers.RegexField(r"^[a-zA-Z0-9_.-]{1,80}$", required=False)
    action = serializers.RegexField(r"^[a-zA-Z0-9_.-]{1,80}$", required=False)
    resource_type = serializers.RegexField(r"^[a-zA-Z0-9_.-]{1,80}$", required=False)
    result = serializers.ChoiceField(choices=SecurityAuditEvent.Result.choices, required=False)
    role = serializers.CharField(required=False, max_length=150)
    permission = serializers.RegexField(r"^[a-zA-Z0-9_.-]{1,150}$", required=False)
    change_type = serializers.ChoiceField(choices=["added", "removed", "both"], required=False)
    date_from = serializers.DateField(required=False)
    date_to = serializers.DateField(required=False)

    def validate(self, attrs):
        if any(not 3 <= attrs[key].year <= 9997 for key in ("date_from", "date_to") if key in attrs):
            raise ValidationError("Dates must be between years 3 and 9997.")
        return attrs


class HistoryFilters(AuditFilters):
    action = None
    resource_type = None
    result = None


class EventFilters(AuditFilters):
    role = None
    permission = None
    change_type = None


class HistoryRow(serializers.Serializer):
    id = serializers.IntegerField()
    role = serializers.CharField()
    changed_by = serializers.CharField()
    scope = serializers.CharField()
    added = serializers.ListField(child=serializers.CharField())
    removed = serializers.ListField(child=serializers.CharField())
    changed_at = serializers.DateTimeField()


class EventRow(serializers.Serializer):
    id = serializers.IntegerField()
    facility = serializers.CharField()
    actor = serializers.CharField(allow_null=True)
    action = serializers.CharField()
    resource_type = serializers.CharField(allow_blank=True)
    target_reference = serializers.CharField(allow_blank=True)
    result = serializers.ChoiceField(choices=SecurityAuditEvent.Result.choices)
    metadata = serializers.JSONField()
    created_at = serializers.DateTimeField()


class HistoryPage(serializers.Serializer):
    results = HistoryRow(many=True)
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)


class EventPage(serializers.Serializer):
    results = EventRow(many=True)
    next = serializers.CharField(allow_null=True)
    previous = serializers.CharField(allow_null=True)


def filters_for(request, kind):
    allowed = {"page_size", "sort", "cursor", "actor", "module", "date_from", "date_to"}
    allowed |= {"role", "permission", "change_type"} if kind == "history" else {"action", "resource_type", "result"}
    if set(request.query_params) - allowed:
        raise ValidationError("Unsupported filter.")
    if any(len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        raise ValidationError("Repeated filters are not supported.")
    serializer = (HistoryFilters if kind == "history" else EventFilters)(data=request.query_params)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    if kind == "history" and any(data.get(key) for key in ("permission", "module", "change_type")):
        if not data.get("date_from") and not data.get("date_to"):
            data["date_to"] = timezone.localdate()
            data["date_from"] = data["date_to"] - timedelta(days=366)
    start, end = data.get("date_from"), data.get("date_to")
    if start and end and (end < start or (end - start).days > 366):
        raise ValidationError("Choose a date range of at most 366 days.")
    return data


def paginate(rows, data, request, kind, facility, timestamp, serialize):
    size = int(data["page_size"])
    descending = data["sort"] == "newest"
    binding = {k: str(v) for k, v in data.items() if k != "cursor"}
    binding.update(user=str(request.user.pk), kind=kind, facility=str(facility or "global"))
    cursor = data.get("cursor")
    direction = "next"
    snapshot = timezone.now()
    if cursor:
        try:
            payload = signing.loads(cursor, salt="hms.audit.workspace", max_age=3600)
            if payload["binding"] != binding:
                raise ValueError
            stamp, pk, direction = payload["stamp"], payload["pk"], payload["direction"]
            if direction not in ("next", "previous"):
                raise ValueError
            from django.utils.dateparse import parse_datetime
            stamp = parse_datetime(stamp)
            snapshot = parse_datetime(payload["snapshot"])
            if stamp is None or snapshot is None:
                raise ValueError
        except (signing.BadSignature, KeyError, TypeError, ValueError):
            raise ValidationError({"cursor": "Invalid or expired cursor."}) from None
        less = descending == (direction == "next")
        op = "lt" if less else "gt"
        rows = rows.filter(Q(**{f"{timestamp}__{op}": stamp}) |
                           Q(**{timestamp: stamp, f"pk__{op}": pk}))
    rows = rows.filter(**{f"{timestamp}__lte": snapshot})
    reverse = direction == "previous"
    order = "-" if descending != reverse else ""
    batch = list(rows.order_by(f"{order}{timestamp}", f"{order}pk")[:size + 1])
    more = len(batch) > size
    batch = batch[:size]
    if reverse:
        batch.reverse()

    def token(row, way):
        return signing.dumps({"binding": binding, "stamp": getattr(row, timestamp).isoformat(),
                              "pk": row.pk, "direction": way, "snapshot": snapshot.isoformat()},
                             salt="hms.audit.workspace")

    return Response({
        "results": [serialize(row) for row in batch],
        "next": token(batch[-1], "next") if batch and (more if not reverse else bool(cursor)) else None,
        "previous": token(batch[0], "previous") if batch and (bool(cursor) if not reverse else more) else None,
    })


def dates(rows, data, field):
    start, end = data.get("date_from"), data.get("date_to")
    if start and not end:
        end = start + timedelta(days=366)
    if end and not start:
        start = end - timedelta(days=366)
    if start:
        rows = rows.filter(**{f"{field}__gte": timezone.make_aware(datetime.combine(start, time.min))})
    if end:
        rows = rows.filter(**{f"{field}__lt": timezone.make_aware(datetime.combine(end + timedelta(days=1), time.min))})
    return rows


@extend_schema(parameters=[HistoryFilters], responses=HistoryPage)
@api_view(["GET"])
@permission_classes(ADMIN_READ)
def permission_history(request):
    if not is_system_admin(request.user):
        raise PermissionDenied("Global permission history requires a system administrator.")
    data = filters_for(request, "history")
    rows = dates(RolePermissionChange.objects.select_related("group", "changed_by"), data, "changed_at")
    for key, field in (("actor", "changed_by__username"), ("role", "group__name")):
        if data.get(key):
            rows = rows.filter(**{field: data[key]})
    # JSON deltas are calculated in PostgreSQL, before pagination.
    if any(data.get(k) for k in ("permission", "module", "change_type")):
        conditions, params = [], []
        added = "EXISTS (SELECT 1 FROM jsonb_array_elements_text(permissions_after) a(value) WHERE NOT permissions_before ? a.value"
        removed = "EXISTS (SELECT 1 FROM jsonb_array_elements_text(permissions_before) a(value) WHERE NOT permissions_after ? a.value"
        match, values = "", []
        if data.get("permission"):
            match += " AND a.value = %s"
            values.append(data["permission"])
        if data.get("module"):
            match += " AND split_part(a.value, '.', 1) = %s"
            values.append(data["module"])
        kind = data.get("change_type")
        if kind in ("added", "removed"):
            conditions.append((added if kind == "added" else removed) + match + ")")
            params.extend(values)
        elif kind == "both":
            conditions.append("(" + added + match + ") OR " + removed + match + "))")
            conditions.extend([added + ")", removed + ")"])
            params.extend(values + values)
        else:
            conditions.append("(" + added + match + ") OR " + removed + match + "))")
            params.extend(values + values)
        rows = rows.extra(where=conditions, params=params)

    def serialize(row):
        before, after = set(row.permissions_before), set(row.permissions_after)
        return {"id": row.pk, "role": row.group.name, "changed_by": row.changed_by.username,
                "scope": row.scope, "added": sorted(after - before), "removed": sorted(before - after),
                "changed_at": row.changed_at}
    return paginate(rows, data, request, "history", None, "changed_at", serialize)


@extend_schema(parameters=[EventFilters], responses=EventPage)
@api_view(["GET"])
@permission_classes(ADMIN_READ)
def security_events(request):
    facility = facility_for_request(request)
    if facility is None or management_scope(request, "admin.read").department:
        raise PermissionDenied("Facility security history requires facility-wide access.")
    data = filters_for(request, "events")
    rows = dates(SecurityAuditEvent.objects.filter(facility=facility).select_related("actor"), data, "created_at")
    for key, field in (("actor", "actor__username"), ("action", "action"),
                       ("result", "result"), ("resource_type", "resource_type")):
        if data.get(key):
            rows = rows.filter(**{field: data[key]})
    if data.get("module"):
        rows = rows.filter(action__startswith=data["module"] + ".")

    def serialize(row):
        reference = row.resource_id if row.resource_type in {"role", "role_assignment", "department", "module"} and row.resource_id.isascii() and row.resource_id.isdecimal() and len(row.resource_id) <= 18 else ""
        return {"id": row.pk, "facility": facility.code, "actor": row.actor.username if row.actor_id else None,
                "action": row.action, "resource_type": row.resource_type, "target_reference": reference, "result": row.result,
                "metadata": _security_event_metadata(row), "created_at": row.created_at}
    return paginate(rows, data, request, "events", facility.pk, "created_at", serialize)
