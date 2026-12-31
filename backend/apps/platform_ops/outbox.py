"""Transactional Outbox & Event Bus service functions (Slice 4.1)."""
import hashlib
import hmac
import json
import os
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.audit import record_security_event
from apps.core.modules import is_module_enabled

from .models import EventDeliveryLog, OutboxEvent, WebhookSubscription

FORBIDDEN_PAYLOAD_KEYS = frozenset({
    "password",
    "secret",
    "signing_secret",
    "token",
    "access_token",
    "refresh_token",
    "api_key",
    "private_key",
    "credential",
    "authorization",
    "cookie",
    "otp",
})


def _validate_payload(value, path=""):
    if isinstance(value, dict):
        for key, item in value.items():
            key_norm = str(key).strip().lower()
            if key_norm in FORBIDDEN_PAYLOAD_KEYS or any(
                part in key_norm for part in ("password", "secret", "private_key", "api_key")
            ):
                raise ValidationError(f"Outbox payload contains forbidden credential field '{key}'.")
            _validate_payload(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _validate_payload(item, f"{path}[{idx}]")


def emit_event(
    *,
    facility,
    event_type: str,
    aggregate_type: str,
    aggregate_id,
    payload: dict | None = None,
    schema_version: int = 1,
) -> OutboxEvent | None:
    """Persist an outbox event inside the caller's atomic transaction.

    Safe no-op when the `outbox` module is disabled for the facility so clinical
    and revenue transitions never break when Phase 4 outbox is switched off.
    """
    if facility is None:
        return None
    if not is_module_enabled(facility, "outbox"):
        return None
    clean_payload = payload if payload is not None else {}
    if not isinstance(clean_payload, dict):
        raise ValidationError("Outbox payload must be a JSON object.")
    _validate_payload(clean_payload)
    return OutboxEvent.objects.create(
        tenant=facility.tenant,
        facility=facility,
        event_type=event_type.strip(),
        schema_version=schema_version,
        aggregate_type=aggregate_type.strip(),
        aggregate_id=str(aggregate_id),
        payload=clean_payload,
        status=OutboxEvent.Status.PENDING,
        next_retry_at=timezone.now(),
    )


def create_subscription(
    *,
    facility,
    name: str,
    target_url: str,
    event_types: list[str],
    signing_secret: str = "",
    signing_key_ref: str = "",
    delivery_mode: str = WebhookSubscription.DeliveryMode.DRY_RUN,
    max_attempts: int = 5,
    actor=None,
    request=None,
) -> WebhookSubscription:
    if not event_types:
        raise ValidationError("Select at least one event type (or '*').")
    digest = hashlib.sha256(signing_secret.encode("utf-8")).hexdigest() if signing_secret else ""
    if not digest and not signing_key_ref.strip():
        raise ValidationError("Provide either a signing secret (hashed on save) or a signing key reference.")
    sub = WebhookSubscription.objects.create(
        tenant=facility.tenant,
        facility=facility,
        name=name.strip(),
        target_url=target_url.strip(),
        event_types=[str(et).strip() for et in event_types if str(et).strip()],
        signing_secret_digest=digest,
        signing_key_ref=signing_key_ref.strip(),
        delivery_mode=delivery_mode,
        max_attempts=max_attempts,
    )
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="outbox.subscription.created",
        result="success",
        resource_type="webhook_subscription",
        resource_id=sub.pk,
        metadata={"delivery_mode": sub.delivery_mode, "event_types": sub.event_types},
    )
    return sub


def _sign_envelope(event: OutboxEvent, subscription: WebhookSubscription) -> tuple[str, str]:
    envelope = {
        "event_id": str(event.event_id),
        "event_type": event.event_type,
        "schema_version": event.schema_version,
        "aggregate_type": event.aggregate_type,
        "aggregate_id": event.aggregate_id,
        "payload": event.payload,
    }
    body = json.dumps(envelope, sort_keys=True, separators=(",", ":"), default=str)
    key_material = ""
    if subscription.signing_key_ref:
        key_material = os.environ.get(subscription.signing_key_ref, "")
    if not key_material:
        key_material = subscription.signing_secret_digest or subscription.signing_key_ref or "dry-run"
    sig = hmac.new(key_material.encode("utf-8"), body.encode("utf-8"), hashlib.sha256).hexdigest()
    return body, f"sha256={sig}"


@transaction.atomic
def relay_outbox_events(*, facility=None, limit: int = 50, now=None, transport=None) -> dict:
    """Claim and relay due outbox events using SELECT FOR UPDATE SKIP LOCKED."""
    now = now or timezone.now()
    qs = (
        OutboxEvent.objects.select_for_update(skip_locked=True)
        .filter(status__in=[OutboxEvent.Status.PENDING, OutboxEvent.Status.FAILED])
        .filter(Q(next_retry_at__isnull=True) | Q(next_retry_at__lte=now))
        .select_related("facility", "tenant")
        .order_by("created_at", "id")
    )
    if facility is not None:
        qs = qs.filter(facility=facility)

    events = list(qs[:limit])
    summary = {"processed": 0, "delivered": 0, "failed": 0, "dead_letter": 0, "skipped": 0}

    for event in events:
        if not is_module_enabled(event.facility, "outbox"):
            continue
        attempt_no = event.attempts + 1
        subs = [
            sub
            for sub in WebhookSubscription.objects.filter(facility=event.facility, is_active=True)
            if "*" in sub.event_types or event.event_type in sub.event_types
        ]
        summary["processed"] += 1

        if not subs:
            EventDeliveryLog.objects.create(
                tenant=event.tenant,
                facility=event.facility,
                event=event,
                subscription=None,
                attempt_no=attempt_no,
                outcome=EventDeliveryLog.Outcome.SKIPPED,
                detail="No active matching webhook subscription.",
            )
            event.status = OutboxEvent.Status.DELIVERED
            event.attempts = attempt_no
            event.delivered_at = now
            event.next_retry_at = None
            event.last_error = ""
            event.save(update_fields=["status", "attempts", "delivered_at", "next_retry_at", "last_error"])
            summary["skipped"] += 1
            summary["delivered"] += 1
            continue

        all_ok = True
        failures = []
        failed_max_attempts = []
        for sub in subs:
            body, signature = _sign_envelope(event, sub)
            if sub.delivery_mode == WebhookSubscription.DeliveryMode.DRY_RUN:
                ok, code, detail = True, 200, "Dry-run delivery recorded."
            elif transport is not None:
                try:
                    ok, code, detail = transport(sub, body, signature)
                except Exception as exc:
                    ok, code, detail = False, 502, str(exc)[:280] or "Transport error"
            else:
                ok, code, detail = False, 503, "No outbound HTTP transport configured."

            if ok:
                EventDeliveryLog.objects.create(
                    tenant=event.tenant,
                    facility=event.facility,
                    event=event,
                    subscription=sub,
                    attempt_no=attempt_no,
                    outcome=EventDeliveryLog.Outcome.DELIVERED,
                    response_code=code,
                    signature_header=signature,
                    detail=detail[:300],
                )
            else:
                all_ok = False
                failures.append(detail[:300])
                failed_max_attempts.append(sub.max_attempts)
                outcome = (
                    EventDeliveryLog.Outcome.DEAD_LETTER
                    if attempt_no >= sub.max_attempts
                    else EventDeliveryLog.Outcome.FAILED
                )
                EventDeliveryLog.objects.create(
                    tenant=event.tenant,
                    facility=event.facility,
                    event=event,
                    subscription=sub,
                    attempt_no=attempt_no,
                    outcome=outcome,
                    response_code=code,
                    signature_header=signature,
                    detail=detail[:300],
                )

        event.attempts = attempt_no
        if all_ok:
            event.status = OutboxEvent.Status.DELIVERED
            event.delivered_at = now
            event.next_retry_at = None
            event.last_error = ""
            summary["delivered"] += 1
        else:
            max_att = min(failed_max_attempts) if failed_max_attempts else 5
            event.last_error = "; ".join(failures)[:300]
            if attempt_no >= max_att:
                event.status = OutboxEvent.Status.DEAD_LETTER
                event.next_retry_at = None
                summary["dead_letter"] += 1
            else:
                event.status = OutboxEvent.Status.FAILED
                event.next_retry_at = now + timedelta(seconds=30 * (2 ** (attempt_no - 1)))
                summary["failed"] += 1
        event.save(update_fields=["status", "attempts", "delivered_at", "next_retry_at", "last_error"])

    return summary


@transaction.atomic
def replay_outbox_event(*, facility, event_id, actor=None, request=None) -> tuple[OutboxEvent, bool]:
    """Safely re-queue a failed or dead-letter event for delivery (idempotent if already pending)."""
    event = OutboxEvent.objects.select_for_update().get(pk=event_id, facility=facility)
    if event.status == OutboxEvent.Status.DELIVERED:
        raise ValidationError("Delivered outbox events cannot be replayed.")
    if event.status == OutboxEvent.Status.PENDING:
        return event, False
    event.status = OutboxEvent.Status.PENDING
    event.next_retry_at = timezone.now()
    event.last_error = ""
    event.save(update_fields=["status", "next_retry_at", "last_error"])
    record_security_event(
        request=request,
        actor=actor,
        facility=facility,
        action="outbox.event.replayed",
        result="success",
        resource_type="outbox_event",
        resource_id=event.pk,
        metadata={"event_type": event.event_type, "attempts": event.attempts},
    )
    return event, True
