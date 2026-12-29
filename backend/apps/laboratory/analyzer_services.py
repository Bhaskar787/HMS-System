"""Transactional analyzer setup and intake for isolated synthetic environments."""
from base64 import b64encode
from hashlib import sha256
from secrets import token_urlsafe

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import AuthenticationFailed, ValidationError

from apps.core import crypto
from apps.core.audit import record_security_event

from . import analyzer_access, analyzer_transport
from .models import (
    LabAnalyzerIntakeEvent, LabAnalyzerMapping, LabAnalyzerMessage, LabInstrument, LabInstrumentApproval,
    LabInstrumentCredential, LabInstrumentProfile, LabParameter,
)
from .order_services import OrderConflict


def _audit(request, facility, action, resource, *, actor=None, result="success", **metadata):
    record_security_event(
        request=request, actor=actor, facility=facility, action=f"analyzers.{action}", result=result,
        resource_type=resource._meta.label_lower, resource_id=resource.pk, metadata=metadata,
    )


def instruments(scope):
    return LabInstrument.objects.filter(facility=scope.facility, department=scope.department).order_by("code")


def _instrument(request, instrument_id, permission):
    scope = analyzer_access.staff_scope(request, permission)
    row = get_object_or_404(instruments(scope).select_for_update(), pk=instrument_id)
    return scope, row


def _attribution(user):
    return {"created_by": user, "updated_by": user}


@transaction.atomic
def register(request, *, code, name):
    scope = analyzer_access.staff_scope(request, analyzer_access.CONFIGURE)
    row, created = LabInstrument.objects.get_or_create(
        facility=scope.facility, code=code,
        defaults={"name": name, "department": scope.department, **_attribution(request.user)},
    )
    if not created:
        raise OrderConflict("The instrument code is already registered.")
    _audit(request, scope.facility, "instrument_registered", row, actor=request.user)
    return row


def _draft_mappings(instrument, inputs):
    codes = [entry["instrument_test_code"] for entry in inputs]
    if len(set(codes)) != len(codes):
        raise ValidationError("Instrument test codes must be unique within a profile.")
    parameters = LabParameter.objects.filter(
        pk__in={entry["parameter_id"] for entry in inputs},
        version__department=instrument.department, version__test__facility=instrument.facility,
        version__test__kind="single", version__published_at__isnull=False,
    ).in_bulk()
    rows = []
    for entry in inputs:
        parameter = parameters.get(entry["parameter_id"])
        if not parameter or parameter.version_id != entry["test_version_id"]:
            raise ValidationError("Select a parameter from an exact published test version in this laboratory.")
        unit_label = entry["instrument_unit"]
        if parameter.unit_id != entry["unit_id"] or not (
            unit_label == "" if parameter.unit_id is None else unit_label.strip()
        ):
            raise ValidationError("Mappings require the exact parameter unit and an explicit instrument unit label.")
        rows.append(LabAnalyzerMapping(
            instrument_test_code=entry["instrument_test_code"], instrument_unit=entry["instrument_unit"],
            parameter=parameter, unit_id=parameter.unit_id,
        ))
    return rows


@transaction.atomic
def create_profile(request, instrument_id, *, expected_latest, mappings=None, **settings):
    scope, instrument = _instrument(request, instrument_id, analyzer_access.CONFIGURE)
    previous = instrument.profiles.first()
    if (previous.number if previous else 0) != expected_latest:
        raise OrderConflict("The instrument profile revision changed.")
    if mappings is None and previous:
        mappings = [dict(
            instrument_test_code=entry.instrument_test_code, instrument_unit=entry.instrument_unit,
            test_version_id=entry.parameter.version_id, parameter_id=entry.parameter_id, unit_id=entry.unit_id,
        ) for entry in previous.mappings.select_related("parameter")]
    mapping_rows = _draft_mappings(instrument, mappings or [])
    contributors = set(previous.contributors) if previous and not hasattr(previous, "approval") else set()
    contributors.add(request.user.pk)
    row = LabInstrumentProfile.objects.create(
        instrument=instrument, number=expected_latest + 1, contributors=sorted(contributors),
        **settings, **_attribution(request.user),
    )
    for entry in mapping_rows:
        entry.profile = row
        entry.created_by = request.user
        entry.updated_by = request.user
    LabAnalyzerMapping.objects.bulk_create(mapping_rows)
    _audit(request, scope.facility, "profile_drafted", row, actor=request.user, version=row.number,
           mapping_count=len(mapping_rows))
    return row


@transaction.atomic
def activate(request, instrument_id, profile_id):
    scope, instrument = _instrument(request, instrument_id, analyzer_access.APPROVE)
    row = get_object_or_404(instrument.profiles.select_for_update(), pk=profile_id)
    if instrument.profiles.first() != row or hasattr(row, "approval"):
        raise OrderConflict("Select the latest unapproved profile revision.")
    if request.user.pk in row.contributors:
        raise OrderConflict("An independent Pathologist must approve the draft.")
    LabInstrumentApproval.objects.create(
        profile=row, practitioner=scope.practitioner, **_attribution(request.user),
    )
    instrument.active_profile = row
    instrument.status = LabInstrument.Status.ACTIVE
    instrument.updated_by = request.user
    instrument.save(update_fields=["active_profile", "status", "updated_by", "updated_at"])
    _audit(request, scope.facility, "profile_activated", row, actor=request.user, version=row.number)
    return row


def latest_credential(instrument):
    return instrument.credentials.order_by("-created_at", "-id").first()


def _revoke(credential, actor):
    credential.revoked_by = actor
    credential.revoked_at = timezone.now()
    credential.updated_by = actor
    credential.save(update_fields=["revoked_at", "revoked_by", "updated_by", "updated_at"])


@transaction.atomic
def rotate(request, instrument_id, *, expected_latest_credential):
    scope, instrument = _instrument(request, instrument_id, analyzer_access.CONFIGURE)
    previous = latest_credential(instrument)
    if instrument.status != LabInstrument.Status.ACTIVE:
        raise OrderConflict("Activate an approved synthetic profile before issuing a credential.")
    if (previous.pk if previous else None) != expected_latest_credential:
        raise OrderConflict("The latest credential changed.")
    if previous and previous.revoked_at is None:
        _revoke(previous, request.user)
    secret = token_urlsafe(32)
    row = LabInstrumentCredential.objects.create(
        instrument=instrument, secret_digest=analyzer_transport.digest_secret(secret),
        **_attribution(request.user),
    )
    _audit(request, scope.facility, "credential_rotated", row, actor=request.user, replaced=bool(previous))
    return row, f"Analyzer {row.pk.hex}.{secret}"


@transaction.atomic
def revoke(request, instrument_id, credential_id):
    scope, instrument = _instrument(request, instrument_id, analyzer_access.CONFIGURE)
    row = get_object_or_404(instrument.credentials.all(), pk=credential_id)
    if row.revoked_at is None:
        _revoke(row, request.user)
        _audit(request, scope.facility, "credential_revoked", row, actor=request.user)
    return row


@transaction.atomic
def suspend(request, instrument_id):
    scope, instrument = _instrument(request, instrument_id, analyzer_access.CONFIGURE)
    if instrument.status != LabInstrument.Status.SUSPENDED:
        credential = instrument.credentials.filter(revoked_at__isnull=True).first()
        if credential:
            _revoke(credential, request.user)
            _audit(request, scope.facility, "credential_revoked", credential, actor=request.user)
        instrument.status = LabInstrument.Status.SUSPENDED
        instrument.updated_by = request.user
        instrument.save(update_fields=["status", "updated_by", "updated_at"])
        _audit(request, scope.facility, "instrument_suspended", instrument, actor=request.user)
    return instrument


def _locked_device(principal, credential_id):
    scope = LabInstrument.objects.filter(pk=principal.instrument_id).values("facility_id", "department_id").first()
    if scope is None:
        raise AuthenticationFailed("Invalid analyzer credential.")
    facility, department = analyzer_access.operating_scope(**scope)
    device = LabInstrument.objects.select_for_update().filter(
        pk=principal.instrument_id, facility=facility, department=department, status=LabInstrument.Status.ACTIVE,
    ).first()
    if not device or not device.credentials.filter(pk=credential_id, revoked_at__isnull=True).exists():
        raise AuthenticationFailed("Invalid analyzer credential.")
    profile = device.profiles.filter(pk=device.active_profile_id, approval__isnull=False).first()
    if not profile:
        raise AuthenticationFailed("Invalid analyzer credential.")
    return facility, device, profile


@transaction.atomic
def intake(request, data, received_at):
    facility, device, profile = _locked_device(request.user, request.auth)
    if len(data) > profile.max_payload_bytes:
        raise analyzer_transport.PayloadTooLarge()
    identifier, reason = analyzer_transport.validate_payload(data)
    digest = sha256(data).hexdigest()
    deliveries = LabAnalyzerMessage.objects.filter(instrument=device, external_id=identifier)
    replay = deliveries.filter(content_hash=digest).first()
    if replay:
        return replay, True
    original = deliveries.filter(conflicts_with__isnull=True).first() if identifier is not None else None
    if original:
        reason = "identifier_conflict"
    row = LabAnalyzerMessage.objects.create(
        instrument=device, profile=profile, credential_id=request.auth,
        external_id=identifier, received_at=received_at, content_hash=digest,
        payload_size=len(data), encrypted_payload=crypto.encrypt(b64encode(data).decode("ascii")),
        status=LabAnalyzerMessage.Status.QUARANTINED if reason else LabAnalyzerMessage.Status.RECEIVED,
        reason=reason, conflicts_with=original,
    )
    LabAnalyzerIntakeEvent.objects.bulk_create([
        LabAnalyzerIntakeEvent(message=row, sequence=1, kind="received"),
        LabAnalyzerIntakeEvent(message=row, sequence=2, kind="quarantined" if reason else "validated", reason=reason),
    ])
    _audit(request, facility, "intake_quarantined" if reason else "intake_received", row,
           result="failure" if reason else "success", reason=reason, instrument=str(device.pk))
    return row, False
