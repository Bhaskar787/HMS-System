"""Shared validation for explicitly registered lifecycle operations.

There are no manual hard delete policies in B3N1. Model services must register
an approved policy before they can use this foundation.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from hashlib import sha256
import json
import secrets
from types import MappingProxyType
from typing import Callable

from django.contrib.auth import get_user_model
from django.contrib.auth.hashers import check_password
from django.core import signing
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import connection, transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from apps.identity.access import (
    department_for_request, department_scope_is_valid, facility_for_request, user_has_permission,
)
from .audit import record_security_event
from .models import LifecycleConfirmation


class LifecycleConflict(APIException):
    status_code = 409
    default_detail = "The record or its dependencies changed. Review the action again."
    default_code = "lifecycle_conflict"


@dataclass(frozen=True)
class LifecyclePolicy:
    model: type
    permission: str
    # Must enforce ownership and facility/department scope for this model.
    authorize: Callable
    # Must lock relevant dependencies, validate state and return a JSON snapshot.
    inspect_locked: Callable
    audit_action: str
    scope_resolver: Callable | None = field(default=None, kw_only=True)


@dataclass(frozen=True)
class HardDeletePolicy(LifecyclePolicy):
    """A policy explicitly approved for permanent deletion."""

    # Returns only a privacy-reviewed, user-visible dependency summary.
    preview: Callable


# No current business record qualifies for manual permanent deletion.
HARD_DELETE_POLICIES = MappingProxyType({})
CONFIRMATION_LIFETIME = timedelta(minutes=5)
PREVIEW_SALT = "hms.lifecycle.hard-delete-preview.v1"
HARD_DELETE_REASONS = frozenset({"erroneous_record", "duplicate_record", "retention_expired"})


def _digest(value):
    return sha256(value.encode("utf-8")).hexdigest()


def _state_digest(snapshot):
    return _digest(json.dumps(snapshot, sort_keys=True, separators=(",", ":")))


def _reason(value):
    if not isinstance(value, str) or not 8 <= len(value.strip()) <= 500:
        raise ValidationError({"reason": "Provide a reason of 8 to 500 characters."})
    return value.strip()


def _hard_reason(value):
    value = _reason(value)
    if value not in HARD_DELETE_REASONS:
        raise ValidationError({"reason": "Select an approved reason code."})
    return value


def _locked_resource(request, model, resource_id):
    policy = HARD_DELETE_POLICIES.get(model)
    if policy is None:
        raise PermissionDenied("This operation is not available.")
    return _validate_resource(request, policy, resource_id)


def _validate_resource(request, policy, resource_id):
    model = policy.model
    if not request.user.is_authenticated or not request.user.is_active:
        raise PermissionDenied("This operation is not available.")
    # Re-read the actor inside the transaction so a stale request user cannot
    # authorize an operation after account deactivation or privilege changes.
    actor = get_user_model().objects.select_for_update(no_key=True).filter(
        pk=request.user.pk, is_active=True
    ).first()
    if actor is None:
        raise PermissionDenied("This operation is not available.")
    request.user = actor
    if policy.scope_resolver:
        try:
            resource = model._default_manager.select_for_update().get(pk=resource_id)
        except (model.DoesNotExist, DjangoValidationError, ValueError, TypeError):
            raise LifecycleConflict() from None
        facility, department = policy.scope_resolver(request, resource)
        if policy.permission and not user_has_permission(
            actor, policy.permission, facility=facility, department=department
        ):
            raise PermissionDenied("Missing lifecycle permission.")
        policy.authorize(request, resource, facility, department)
        return resource, facility, department, _state_digest(policy.inspect_locked(resource, facility, department))
    facility = facility_for_request(request)
    if facility is None or not department_scope_is_valid(request):
        raise PermissionDenied("Select an authorized scope.")
    department = department_for_request(request)
    if not user_has_permission(request.user, policy.permission, facility=facility, department=department):
        raise PermissionDenied("Missing lifecycle permission.")
    try:
        resource = model._default_manager.select_for_update().get(pk=resource_id)
    except (model.DoesNotExist, DjangoValidationError, ValueError, TypeError):
        raise LifecycleConflict() from None
    policy.authorize(request, resource, facility, department)
    snapshot = policy.inspect_locked(resource, facility, department)
    return resource, facility, department, _state_digest(snapshot)


@transaction.atomic
def issue_lifecycle_confirmation(request, *, policy, resource_id):
    """Issue a short-lived receipt after a model-specific authorized preview."""
    resource, facility, department, state = _validate_resource(request, policy, resource_id)
    details = policy.inspect_locked(resource, facility, department)
    if details.get("blockers"):
        return {"dependencies": details["dependencies"], "blockers": details["blockers"], "confirmation": None}
    token = secrets.token_urlsafe(32)
    now = timezone.now()
    LifecycleConfirmation.objects.create(
        token_digest=_digest(token), actor=request.user, facility=facility, department=department,
        action=policy.audit_action, resource_type=policy.model._meta.label_lower, resource_id=str(resource.pk),
        state_digest=state, reason_digest="", authenticated_at=now, expires_at=now + CONFIRMATION_LIFETIME,
    )
    return {"dependencies": details["dependencies"], "blockers": [], "confirmation": token}


def consume_lifecycle_confirmation(request, *, policy, resource_id, token):
    """Consume inside the mutation transaction after rechecking current dependencies."""
    if not connection.in_atomic_block:
        raise RuntimeError("Lifecycle mutation requires an enclosing transaction.")
    if not isinstance(token, str) or len(token) > 128:
        raise LifecycleConflict("A fresh confirmation is required.")
    resource, facility, department, state = _validate_resource(request, policy, resource_id)
    now = timezone.now()
    receipt = LifecycleConfirmation.objects.select_for_update().filter(
        token_digest=_digest(token), actor=request.user, facility=facility, department=department,
        action=policy.audit_action, resource_type=policy.model._meta.label_lower, resource_id=str(resource.pk),
        consumed_at__isnull=True, expires_at__gt=now,
    ).first()
    if not receipt or receipt.state_digest != state:
        raise LifecycleConflict("Confirmation expired or dependencies changed. Review again.")
    receipt.consumed_at = now
    receipt.save(update_fields=["consumed_at"])
    return resource, facility, department


@contextmanager
def lifecycle_operation(request, *, policy, resource_id, reason, confirmed):
    """For a model specific service inside its own atomic transaction."""
    if isinstance(policy, HardDeletePolicy):
        raise PermissionDenied("Use the approved hard deletion confirmation workflow.")
    if not connection.in_atomic_block:
        raise RuntimeError("Lifecycle mutation requires an enclosing transaction.")
    reason = _reason(reason)
    if confirmed is not True:
        raise ValidationError("Confirmation is required.")
    resource, facility, _, _ = _validate_resource(request, policy, resource_id)
    yield resource
    record_security_event(
        request=request, actor=request.user, facility=facility, action=policy.audit_action,
        result="success", resource_type=policy.model._meta.label_lower, resource_id=resource_id,
        metadata={"reason_digest": _digest(reason)},
    )


def _preview_binding(request, model, resource, facility, department, state):
    return {"actor": str(request.user.pk), "resource_type": model._meta.label_lower,
            "resource_id": str(resource.pk), "facility": str(facility.pk),
            "department": str(department.pk) if department else None, "state": state,
            "action": "hard_delete"}


@transaction.atomic
def preview_hard_delete(request, *, model, resource_id):
    """Return the approved summary and a short-lived, state-bound review receipt."""
    resource, facility, department, state = _locked_resource(request, model, resource_id)
    policy = HARD_DELETE_POLICIES[model]
    summary = policy.preview(resource, facility, department)
    binding = _preview_binding(request, model, resource, facility, department, state)
    return {"resource_id": str(resource.pk), "dependencies": summary,
            "receipt": signing.dumps(binding, salt=PREVIEW_SALT)}


@transaction.atomic
def issue_hard_delete_confirmation(request, *, model, resource_id, reason, password, preview_receipt):
    """Called only by an approved, rate limited model specific service."""
    reason = _hard_reason(reason)
    resource, facility, department, state = _locked_resource(request, model, resource_id)
    if not isinstance(preview_receipt, str) or len(preview_receipt) > 2048:
        raise LifecycleConflict("A fresh dependency preview is required.")
    try:
        reviewed = signing.loads(preview_receipt, salt=PREVIEW_SALT,
                               max_age=int(CONFIRMATION_LIFETIME.total_seconds()))
    except (signing.BadSignature, TypeError, ValueError):
        raise LifecycleConflict("A fresh dependency preview is required.") from None
    if reviewed != _preview_binding(request, model, resource, facility, department, state):
        raise LifecycleConflict("The dependency preview changed. Review it again.")
    actor = get_user_model().objects.select_for_update().get(pk=request.user.pk)
    if not actor.is_active or not isinstance(password, str) or not check_password(password, actor.password):
        raise PermissionDenied("Recent authentication is required.")
    token = secrets.token_urlsafe(32)
    now = timezone.now()
    LifecycleConfirmation.objects.create(
        token_digest=_digest(token), actor=actor, facility=facility, department=department,
        action="hard_delete", resource_type=model._meta.label_lower, resource_id=str(resource.pk),
        state_digest=state, reason_digest=_digest(reason), authenticated_at=now,
        expires_at=now + CONFIRMATION_LIFETIME,
    )
    return token


@contextmanager
def confirmed_hard_delete(request, *, model, resource_id, reason, typed_confirmation, token):
    """Validate and consume inside the caller's transaction.

    The approved model service performs its own mutation inside this context.
    No generic deletion endpoint or executable policy is registered here.
    """
    if not connection.in_atomic_block:
        raise RuntimeError("Lifecycle mutation requires an enclosing transaction.")
    reason = _hard_reason(reason)
    if typed_confirmation != "DELETE" or not isinstance(token, str) or len(token) > 128:
        raise ValidationError("Valid typed confirmation is required.")
    resource, facility, department, state = _locked_resource(request, model, resource_id)
    now = timezone.now()
    confirmation = LifecycleConfirmation.objects.select_for_update().filter(
        token_digest=_digest(token), actor=request.user, facility=facility, department=department,
        action="hard_delete", resource_type=model._meta.label_lower, resource_id=str(resource.pk),
        consumed_at__isnull=True, expires_at__gt=now, authenticated_at__gt=now - CONFIRMATION_LIFETIME,
    ).first()
    if not confirmation or confirmation.state_digest != state or confirmation.reason_digest != _digest(reason):
        raise LifecycleConflict("Confirmation is invalid, expired, used, or the record changed.")
    confirmation.consumed_at = now
    confirmation.save(update_fields=["consumed_at"])
    yield resource
    record_security_event(
        request=request, actor=request.user, facility=facility, action="lifecycle.hard_delete",
        result="success", resource_type=model._meta.label_lower, resource_id=resource_id,
        metadata={"reason_code": reason},
    )
