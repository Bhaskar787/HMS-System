"""Persistent, actor-scoped booking retries."""
import hashlib
import json
import uuid
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import APIException, ValidationError

from .models import BookingRequest, Slot
from .scope import validate_scope


class BookingIntentConflict(APIException):
    status_code = 409
    default_detail = "This booking key was already used for a different request."


def book_with_key(data, *, scope, key=None):
    from .services import book, _lock_practitioner, _portal_mutation_gate, demo_confirmation_enabled
    if not key:
        return book(**data, scope=scope)
    try:
        key = uuid.UUID(str(key))
    except ValueError as error:
        raise ValidationError({"Idempotency-Key": "A UUID is required."}) from error
    if not scope or not scope.actor or not scope.facility_id:
        from rest_framework.exceptions import PermissionDenied
        raise PermissionDenied()
    _portal_mutation_gate(scope, "appointments")
    payload = {"patient_id": str(data["patient_id"]), "slot_id": int(data["slot_id"]),
               "channel": data.get("channel", "counter")}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    audience = "patient" if scope.permission == "patient" else "staff"
    with transaction.atomic():
        slot = Slot.objects.filter(pk=payload["slot_id"]).first()
        if slot is None:
            from .services import BookingError
            raise BookingError("Slot not found.")
        validate_scope(scope, facility_id=slot.facility_id, department_id=slot.department_id,
                       practitioner_id=slot.practitioner_id, patient_id=payload["patient_id"])
        from django.contrib.auth import get_user_model
        # Portal cancellation locks the patient account before the practitioner.
        # Staff issuance locks the practitioner before the staff account.
        actor_lock = get_user_model().objects.select_for_update(no_key=True)
        if scope.permission == "patient":
            from apps.portal.models import PatientAccount
            from rest_framework.exceptions import PermissionDenied
            if not PatientAccount.objects.select_for_update().filter(
                user_id=scope.actor.pk, patient_id=scope.patient_id
            ).exists():
                raise PermissionDenied("Patient unavailable.")
            actor_lock.get(pk=scope.actor.pk)
        _lock_practitioner(slot.practitioner_id)
        if scope.permission != "patient":
            actor_lock.get(pk=scope.actor.pk)
        from apps.patients.models import Patient
        if not Patient.objects.filter(pk=payload["patient_id"], registered_facility_id=scope.facility_id,
                                      status=Patient.Status.ACTIVE, is_restricted=False).exists():
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied("Patient unavailable.")
        if audience == "patient" and not demo_confirmation_enabled():
            from apps.portal.access import PortalBookingUnavailable
            raise PortalBookingUnavailable()
        lookup = dict(actor=scope.actor, facility_id=scope.facility_id, audience=audience, operation="book", key=key)
        existing = BookingRequest.objects.select_related("appointment").filter(**lookup).first()
        if existing:
            if existing.fingerprint != fingerprint or existing.expires_at <= timezone.now():
                raise BookingIntentConflict()
            return existing.appointment
        appointment = book(**data, scope=scope)
        BookingRequest.objects.create(**lookup, fingerprint=fingerprint, appointment=appointment,
            expires_at=timezone.now() + timedelta(hours=settings.BOOKING_KEY_RETENTION_HOURS))
        return appointment
