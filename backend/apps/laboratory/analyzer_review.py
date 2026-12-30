"""Review transport evidence and promote exact scoped observations into working results."""
import json
import re
from base64 import b64decode
from dataclasses import dataclass, replace
from hashlib import sha256

from cryptography.fernet import InvalidToken
from django.db import transaction
from django.db.models import CharField, Exists, OuterRef, Subquery, Value
from django.db.models.functions import Coalesce
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core import crypto
from apps.core.audit import record_security_event
from apps.identity.models import PractitionerProfile

from . import analyzer_access, analyzer_transport, result_services
from .models import (
    LabAnalyzerCandidate, LabAnalyzerImport, LabAnalyzerMapping, LabAnalyzerMessage, LabAnalyzerReviewAttempt,
    LabInstrument, LabOrder, LabParameter, LabResultSet, LabSpecimen, LabSpecimenAssignment,
)
from .order_access import RESULT_ENTER, WORKLIST_READ, _assignment_authority, authorize_order
from .order_services import OrderConflict, _existing
from .result_serializers import ExactDecimalField
from .specimen_models import BARCODE_PATTERN
from .specimen_selectors import ready_items

REVIEW = "analyzers.review"
BARCODE = re.compile(BARCODE_PATTERN)


def scope_for(request, *, lock=False, promote=False):
    analyzer_access.require_analyzer_environment(request)
    scope = authorize_order(request, RESULT_ENTER if promote else WORKLIST_READ, lock=lock, bench=True)
    analyzer_access.operating_scope(scope.facility.pk, scope.department.pk)
    council = PractitionerProfile.objects.values_list("council", flat=True).get(staff__user=request.user)
    role = "Lab technologist" if council == PractitionerProfile.Council.NHPC else "Pathologist"
    wide = _assignment_authority(request.user, scope.facility, scope.department, (role,), {REVIEW}, lock=lock)
    return replace(scope, facility_wide=scope.facility_wide and wide)


def _specimens(scope):
    return LabSpecimen.objects.filter(order__in=scope.orders(), order__status=LabOrder.Status.IN_PROGRESS)


def inbox(scope, filters=None):
    filters = filters or {}
    # Even a prior match remains private if the patient is no longer in scope.
    private_matches = LabAnalyzerReviewAttempt.objects.filter(
        message_id=OuterRef("pk"), specimen__isnull=False,
    ).exclude(specimen__order__in=scope.orders())
    last = LabAnalyzerReviewAttempt.objects.filter(message_id=OuterRef("pk")).order_by("-number")
    rows = LabAnalyzerMessage.objects.filter(
        instrument__facility=scope.facility, instrument__department=scope.department,
    ).filter(~Exists(private_matches)).annotate(
        review_status=Coalesce(Subquery(last.values("status")[:1]), Value("pending"), output_field=CharField()),
        review_number=Subquery(last.values("number")[:1]),
        imported=Exists(LabAnalyzerImport.objects.filter(message_id=OuterRef("pk"))),
    )
    if "instrument_id" in filters:
        rows = rows.filter(instrument_id=filters["instrument_id"])
    if "status" in filters:
        status = filters["status"]
        if status == "imported":
            rows = rows.filter(imported=True)
        else:
            rows = rows.filter(review_status=status, imported=False)
    return rows.order_by("-received_at", "-pk")


@dataclass(frozen=True)
class Candidate:
    wire_index: int
    mapping: LabAnalyzerMapping
    assignment: LabSpecimenAssignment
    value: str
    typed: dict

    @property
    def identity(self):
        return self.wire_index, self.mapping.pk, self.assignment.pk


@dataclass(frozen=True)
class Resolution:
    reason: str
    specimen: LabSpecimen | None = None
    candidates: tuple[Candidate, ...] = ()


def _load(message):
    try:
        data = b64decode(crypto.decrypt(message.encrypted_payload), validate=True)
    except (InvalidToken, ValueError):
        return None
    if len(data) != message.payload_size or sha256(data).hexdigest() != message.content_hash:
        return None
    identifier, reason = analyzer_transport.validate_payload(data)
    if reason or identifier != message.external_id:
        return None
    return json.loads(data)


def _typed_value(mapping, value):
    parameter = mapping.parameter
    if parameter.value_type == LabParameter.ValueType.DECIMAL:
        literal, decimal = ExactDecimalField().run_validation(value)
        if len(literal.partition(".")[2]) > parameter.precision:
            raise ValidationError("Value exceeds the pinned parameter precision.")
        return {"numeric_value": (literal, decimal), **({"unit_id": mapping.unit_id} if mapping.unit_id else {})}
    if parameter.value_type == LabParameter.ValueType.CODED:
        if value not in parameter.allowed_values:
            raise ValidationError("Value does not match the pinned parameter codes.")
        return {"coded_value": value}
    if not value.strip():
        raise ValidationError("Value does not contain text.")
    return {"text_value": value}


def _match_candidates(message, specimen, observations):
    mappings = {mapping.instrument_test_code: mapping for mapping in
                message.profile.mappings.select_related("parameter", "unit")}
    active = list(specimen.assignments.filter(deactivated_by__isnull=True, replacement__isnull=True)
                  .select_related("ordered_test"))
    ready = set(ready_items().filter(pk__in=[row.ordered_test_id for row in active], ready_for_testing=True)
                .values_list("pk", flat=True))
    candidates = []
    seen = set()
    for index, observed in enumerate(observations):
        mapping = mappings.get(observed["test_code"])
        if not mapping:
            return Resolution("mapping_missing", specimen)
        if observed["unit"] != mapping.instrument_unit:
            return Resolution("unit_mismatch", specimen)
        slots = [entry for entry in active if entry.ordered_test.test_version_id == mapping.parameter.version_id]
        if not slots:
            return Resolution("assignment_unavailable", specimen)
        if len(slots) != 1 or (slots[0].ordered_test_id, mapping.parameter_id) in seen:
            return Resolution("ambiguous_mapping", specimen)
        assignment = slots[0]
        if assignment.ordered_test_id not in ready:
            return Resolution("assignment_unavailable", specimen)
        try:
            value = _typed_value(mapping, observed["value"])
        except ValidationError:
            return Resolution("invalid_observation", specimen)
        seen.add((assignment.ordered_test_id, mapping.parameter_id))
        candidates.append(Candidate(index, mapping, assignment, observed["value"], value))
    return Resolution("", specimen, tuple(candidates))


def resolve(scope, instrument, message):
    if message.status != LabAnalyzerMessage.Status.RECEIVED:
        return Resolution("transport_quarantined")
    if instrument.status != LabInstrument.Status.ACTIVE or instrument.active_profile_id != message.profile_id:
        return Resolution("stale_profile")
    payload = _load(message)
    if payload is None:
        return Resolution("payload_integrity")
    barcode = payload["specimen_reference"].removeprefix("SIM-")
    specimen = _specimens(scope).filter(barcode=barcode).first() if BARCODE.fullmatch(barcode) else None
    if not specimen:
        return Resolution("specimen_unavailable")
    if specimen.status != LabSpecimen.Status.ACCEPTED:
        return Resolution("specimen_not_accepted", specimen)
    return _match_candidates(message, specimen, payload["observations"])


def _message(scope, message_id, *, lock=False):
    row = get_object_or_404(inbox(scope).select_related("profile"), pk=message_id)
    instruments = LabInstrument.objects.filter(facility=scope.facility, department=scope.department)
    if lock:
        instruments = instruments.select_for_update(of=("self",))
    return row, get_object_or_404(instruments, pk=row.instrument_id)


def _audit(request, scope, row, action, **metadata):
    record_security_event(request=request, actor=request.user, facility=scope.facility,
                          action=f"analyzers.{action}", result="success", resource_type=row._meta.label_lower,
                          resource_id=row.pk, metadata=metadata)


@transaction.atomic
def validate(request, message_id, expected_review):
    scope = scope_for(request, lock=True)
    message, instrument = _message(scope, message_id, lock=True)
    if (message.review_number or 0) != expected_review or message.imported:
        raise OrderConflict("The analyzer review state changed.")
    resolution = resolve(scope, instrument, message)
    if resolution.specimen is not None:
        _existing(scope, resolution.specimen.order_id, lock=True)
        resolution = resolve(scope, instrument, message)
    reason = resolution.reason
    attempt = LabAnalyzerReviewAttempt.objects.create(
        message=message, number=expected_review + 1, specimen=resolution.specimen,
        status=LabAnalyzerReviewAttempt.Status.QUARANTINED if reason else LabAnalyzerReviewAttempt.Status.VALIDATED,
        reason=reason, created_by=request.user, updated_by=request.user,
    )
    LabAnalyzerCandidate.objects.bulk_create([
        LabAnalyzerCandidate(attempt=attempt, wire_index=row.wire_index, mapping=row.mapping,
                             assignment=row.assignment, created_by=request.user, updated_by=request.user)
        for row in resolution.candidates
    ])
    _audit(request, scope, attempt, "review_recorded", reason=reason)
    return attempt


def _validated(scope, instrument, message, attempt):
    resolution = resolve(scope, instrument, message)
    if resolution.reason:
        return resolution, []
    staged = list(attempt.candidates.select_related("mapping", "assignment"))
    if tuple(row.identity for row in resolution.candidates) != tuple(
        (row.wire_index, row.mapping_id, row.assignment_id) for row in staged
    ):
        return Resolution("review_stale", resolution.specimen), []
    return resolution, staged


def _eligible_targets(request, scope, message, candidates):
    if message.imported or not candidates:
        return []
    try:
        entry_scope = authorize_order(request, RESULT_ENTER, bench=True)
    except PermissionDenied:
        return []
    items = {}
    for candidate in candidates:
        items.setdefault(candidate["ordered_test_id"], set()).add(candidate["parameter_id"])
    results = LabResultSet.objects.filter(
        ordered_test_id__in=items, ordered_test__order__in=scope.orders(),
        ordered_test__assigned_to__staff__user=request.user,
        state=LabResultSet.State.WORKING, invalidated_by__isnull=True,
    ).filter(ordered_test__order__in=entry_scope.orders()).prefetch_related("observations").order_by("ordered_test_id")
    targets = []
    for row in results:
        occupied = {obs.parameter_id for obs in row.observations.all() if obs.generation == row.revision}
        if occupied.intersection(items[row.ordered_test_id]):
            return []
        targets.append({"ordered_test_id": row.ordered_test_id, "result_id": row.pk, "expected_revision": row.revision})
    return targets if len(targets) == len(items) else []


@transaction.atomic
def detail(request, message_id):
    scope = scope_for(request)
    message, instrument = _message(scope, message_id)
    attempt = message.reviews.first()
    visible = []
    blocker = ""
    if attempt and attempt.status == LabAnalyzerReviewAttempt.Status.VALIDATED:
        resolution, staged = _validated(scope, instrument, message, attempt)
        blocker = resolution.reason
        for source, row in zip(staged, resolution.candidates, strict=True):
            visible.append({
                "id": source.pk, "parameter_id": row.mapping.parameter_id, "parameter": row.mapping.parameter.name,
                "value": row.value, "unit": row.mapping.unit.symbol if row.mapping.unit else "",
                "unit_id": row.mapping.unit_id, "ordered_test_id": row.assignment.ordered_test_id,
            })
    _audit(request, scope, message, "review_viewed")
    return message, attempt, blocker, visible, _eligible_targets(request, scope, message, visible)


@transaction.atomic
def promote(request, message_id, *, expected_review, targets):
    scope = scope_for(request, lock=True, promote=True)
    message, instrument = _message(scope, message_id, lock=True)
    attempt = message.reviews.first()
    if message.imported or not attempt or attempt.number != expected_review or attempt.status != "validated":
        raise OrderConflict("The selected message review is no longer importable.")
    if attempt.specimen_id is None:
        raise OrderConflict("The selected message has no eligible specimen.")
    _existing(scope, attempt.specimen.order_id, lock=True)
    resolution, staged = _validated(scope, instrument, message, attempt)
    if resolution.reason:
        raise OrderConflict("The approved profile or validated specimen context changed.")

    observations = {}
    for source, candidate in zip(staged, resolution.candidates, strict=True):
        observations.setdefault(candidate.assignment.ordered_test_id, []).append((source, candidate))
    keyed = {target["ordered_test_id"]: target for target in targets}
    if len(keyed) != len(targets) or keyed.keys() != observations.keys():
        raise ValidationError("Supply one eligible working result target for every validated order item.")

    promotion = LabAnalyzerImport.objects.create(
        message=message, attempt=attempt, created_by=request.user, updated_by=request.user,
    )
    imported = []
    for item_id in sorted(keyed):
        target = keyed[item_id]
        order, result, pinned = result_services._working(request, target["result_id"], target["expected_revision"])
        if result.ordered_test_id != item_id:
            raise OrderConflict("The targeted working result no longer matches the validated order item.")
        retain = list(result.observations.filter(generation=result.revision).prefetch_related("sample_links"))
        rows = [{"parameter_id": candidate.mapping.parameter_id, "sample_assignment_ids": [candidate.assignment.pk],
                 **candidate.typed} for _, candidate in observations[item_id]]
        sources = {candidate.mapping.parameter_id: source for source, candidate in observations[item_id]}
        result_services.write_observation_generation(request, order, result, pinned, rows, retain=retain, sources=sources)
        imported.append({"result_id": result.pk, "revision": result.revision})
    _audit(request, scope, promotion, "observations_imported", count=len(staged))
    return promotion, imported
