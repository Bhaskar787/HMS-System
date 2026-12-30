"""Scoped transactional assignment, manual entry and sealed submissions."""
from django.contrib.auth import get_user_model
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import record_security_event
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.patients.selectors import patients_in_department

from .models import LabObservation, LabObservationSample, LabParameter, LabReferenceRule, LabResultSet, LabSpecimen, LabSpecimenAssignment
from .order_access import RESULT_ENTER, WORKLIST_ASSIGN, WORKLIST_READ, _assignment_authority, authorize_order
from .order_services import OrderConflict, _existing
from .result_selectors import bench_items
from .specimen_selectors import ready_items

REFERENCE = LabObservation.ReferenceStatus
AVAILABLE = LabObservation.Availability
VALUES = LabParameter.ValueType


def _audit(request, order, row, action, **metadata):
    record_security_event(
        request=request, actor=request.user, facility=order.facility, action=f"laboratory.result.{action}",
        result="success", resource_type=row._meta.label_lower, resource_id=row.pk, metadata=metadata,
    )


def _item(request, item_id, permission):
    scope = authorize_order(request, permission, lock=True, bench=True)
    rows = bench_items(scope)
    item = get_object_or_404(rows, pk=item_id)
    order = _existing(scope, item.order_id, lock=True)
    item = get_object_or_404(rows.select_for_update(of=("self",)), pk=item_id)
    return scope, order, item


def _accepted(item):
    if not ready_items().filter(pk=item.pk, ready_for_testing=True).exists():
        raise OrderConflict("Every required specimen slot must have a current accepted specimen.")
    return list(LabSpecimenAssignment.objects.filter(
        ordered_test=item, deactivated_by__isnull=True, specimen__status=LabSpecimen.Status.ACCEPTED,
    ).select_related("specimen", "requirement").order_by("pk"))


def _technologist(scope, order, practitioner_id):
    profile = get_object_or_404(PractitionerProfile.objects.select_for_update(nowait=True, of=("self",)),
                                pk=practitioner_id, staff__facility=scope.facility)
    staff = StaffProfile.objects.select_for_update(nowait=True).get(pk=profile.staff_id)
    user = get_user_model().objects.select_for_update(nowait=True, no_key=True).filter(pk=staff.user_id,
                                                                                        is_active=True).first()
    if (not user or staff.status != StaffProfile.Status.ACTIVE or staff.facility_id != scope.facility.pk
            or profile.council != PractitionerProfile.Council.NHPC or not profile.registration_no.strip()
            or (profile.valid_until and profile.valid_until < timezone.localdate())):
        raise PermissionDenied("The assignee must hold current laboratory technologist authority.")
    wide = _assignment_authority(user, scope.facility, scope.department, ("Lab technologist",),
                                 {WORKLIST_READ, RESULT_ENTER}, lock=True)
    if not wide and not patients_in_department(scope.patients(), facility=scope.facility,
                                                department=scope.department).filter(pk=order.patient_id).exists():
        raise PermissionDenied("The assignee lacks applicable patient access.")
    return profile


@transaction.atomic
def assign_work(request, item_id, expected_revision, *, assignee_id=None):
    assignment = assignee_id is not None
    scope, order, item = _item(request, item_id, WORKLIST_ASSIGN if assignment else RESULT_ENTER)
    _accepted(item)
    if item.work_revision != expected_revision or (not assignment and item.assigned_to_id is not None):
        raise OrderConflict("The work assignment revision or claim is no longer current.")
    sealed = [LabResultSet.State.SUBMITTED, LabResultSet.State.VERIFIED]
    if not item.test_version.test.specialty:
        # A later culture result or an amendment may be entered by another technologist.
        sealed.append(LabResultSet.State.AUTHORIZED)
    if item.result_sets.filter(invalidated_by__isnull=True, state__in=sealed).exists():
        raise OrderConflict("Submitted work cannot be reassigned in this phase.")
    assignee = (_technologist(scope, order, assignee_id) if assignment else
                PractitionerProfile.objects.get(staff__user=request.user))
    if item.assigned_to_id == assignee.pk:
        raise OrderConflict("The selected technologist already owns this work.")
    previous = item.assigned_to_id
    item.assigned_to = assignee
    item.work_revision += 1
    item.updated_by = request.user
    item.save(update_fields=["assigned_to", "work_revision", "updated_by"])
    _audit(request, order, item, "reassigned" if previous else ("assigned" if assignment else "claimed"),
           work_revision=item.work_revision, assignee_id=assignee.pk, previous_assignee_id=previous)
    return item.pk


def _owner(request, item):
    if not item.assigned_to_id or item.assigned_to.staff.user_id != request.user.pk:
        raise PermissionDenied("Only the currently assigned technologist may edit this result.")


@transaction.atomic
def create_result(request, item_id, expected_revision, *, specialist=False):
    _, order, item = _item(request, item_id, RESULT_ENTER)
    _owner(request, item)
    if item.work_revision != expected_revision:
        raise OrderConflict("The assignment revision is no longer current.")
    accepted = _accepted(item)
    predecessor = item.result_sets.first()
    follow_up = ""
    if item.test_version.test.specialty and not specialist:
        raise OrderConflict("Start this result on the microbiology and histopathology screen.")
    if predecessor and item.test_version.test.specialty:
        from apps.microbiology.services import follow_up_kind
        follow_up = follow_up_kind(item)
    if (predecessor and not predecessor.invalidated_by_id and predecessor.state != LabResultSet.State.RETURNED
            and not (follow_up and predecessor.state == LabResultSet.State.AUTHORIZED)):
        raise OrderConflict("This item already has a current result revision.")
    number = predecessor.number + 1 if predecessor else 1
    result = LabResultSet.objects.create(
        ordered_test=item, test_version=item.test_version, number=number, supersedes=predecessor, follow_up=follow_up,
        entered_by=request.user, created_by=request.user, updated_by=request.user,
    )
    LabObservationSample.objects.bulk_create(
        LabObservationSample(result_set=result, assignment=assignment, created_by=request.user, updated_by=request.user)
        for assignment in accepted
    )
    if predecessor:
        from .critical_services import record_validity
        from .models import LabCriticalEvent

        record_validity(request, predecessor, LabCriticalEvent.Kind.SUPERSEDED, replacement=result)
        _audit(request, order, result, "correction_created", number=number, supersedes_id=str(predecessor.pk))
    else:
        _audit(request, order, result, "revision_created", number=number)
    return result


def lock_result(request, result_id, permission, *, bench=True):
    scope = authorize_order(request, permission, lock=True, bench=bench)
    row = get_object_or_404(LabResultSet.objects.filter(ordered_test__in=bench_items(scope)).select_related("ordered_test"),
                            pk=result_id)
    order = _existing(scope, row.ordered_test.order_id, lock=True)
    item = get_object_or_404(bench_items(scope).select_for_update(of=("self",)), pk=row.ordered_test_id)
    result = LabResultSet.objects.select_for_update(of=("self",)).select_related("test_version__test").get(pk=row.pk)
    return scope, order, item, result


def _working(request, result_id, expected_revision):
    _, order, item, result = lock_result(request, result_id, RESULT_ENTER)
    _owner(request, item)
    if result.state != LabResultSet.State.WORKING or result.invalidated_by_id or result.revision != expected_revision:
        raise OrderConflict("The working result revision or specimen context is no longer current.")
    active = {row.pk: row for row in _accepted(item)}
    pinned_ids = set(result.sample_links.filter(observation__isnull=True).values_list("assignment_id", flat=True))
    if not pinned_ids or not pinned_ids <= active.keys():
        raise OrderConflict("Start a fresh result revision with the accepted replacement specimen.")
    return order, result, {key: active[key] for key in pinned_ids}


def _reference(parameter, samples, rules):
    matches = set()
    missing = False
    for assignment in samples:
        day = timezone.localdate(assignment.specimen.collected_at)
        candidates = {
            rule.pk for rule in rules
            if rule.parameter_id == parameter.pk and rule.specimen_id == assignment.requirement_id
            and rule.method == assignment.requirement.method and rule.unit_id == parameter.unit_id
            and rule.effective_from <= day and (rule.effective_until is None or day < rule.effective_until)
        }
        matches.update(candidates)
        missing |= not candidates
    if len(matches) > 1:
        return REFERENCE.AMBIGUOUS, None
    if missing or not matches:
        return REFERENCE.MISSING, None
    return REFERENCE.MATCHED, matches.pop()


def _make_observation(result, parameter, row, samples, rules, user):
    fields = {"numeric_value": None, "numeric_literal": "", "coded_value": "", "text_value": "", "unit_id": None}
    supplied = {key for key in ("numeric_value", "coded_value", "text_value", "unit_id") if key in row}
    reason = row.get("unavailable_reason")
    if reason:
        if supplied or samples:
            raise ValidationError("An unavailable observation carries only its approved reason.")
        status, rule_id = REFERENCE.NOT_APPLICABLE, None
    else:
        if not samples:
            raise ValidationError("An observed value must identify its accepted specimen context.")
        expected = {
            VALUES.DECIMAL: {"numeric_value", "unit_id"} if parameter.unit_id else {"numeric_value"},
            VALUES.CODED: {"coded_value"},
            VALUES.TEXT: {"text_value"},
        }[parameter.value_type]
        if supplied != expected:
            raise ValidationError("Enter exactly the value and unit required by the pinned parameter.")
        if parameter.value_type == VALUES.DECIMAL:
            literal, value = row["numeric_value"]
            if len(literal.partition(".")[2]) > parameter.precision or row.get("unit_id") != parameter.unit_id:
                raise ValidationError("The value exceeds the pinned precision or uses the wrong unit.")
            fields.update(numeric_literal=literal, numeric_value=value, unit_id=parameter.unit_id)
        elif parameter.value_type == VALUES.CODED:
            if row["coded_value"] not in parameter.allowed_values:
                raise ValidationError("Choose a value from the pinned parameter's codes.")
            fields["coded_value"] = row["coded_value"]
        else:
            if not row["text_value"].strip():
                raise ValidationError("An observed text value must contain text.")
            fields["text_value"] = row["text_value"]
        status, rule_id = (REFERENCE.NOT_APPLICABLE, None) if parameter.value_type == VALUES.TEXT else _reference(
            parameter, samples, rules)
    return LabObservation(
        result_set=result, parameter=parameter, generation=result.revision, value_type=parameter.value_type,
        availability=AVAILABLE.UNAVAILABLE if reason else AVAILABLE.OBSERVED, unavailable_reason=reason or "",
        reference_status=status, reference_rule_id=rule_id, created_by=user, updated_by=user, **fields,
    )


def write_observation_generation(request, order, result, pinned, rows, *, retain, sources=None):
    """Append a snapshot while preserving observation provenance where required."""
    parameters = result.test_version.parameters.in_bulk()
    parameter_ids = [row["parameter_id"] for row in rows]
    if len(set(parameter_ids)) != len(parameter_ids) or not set(parameter_ids) <= parameters.keys():
        raise ValidationError("Supply each exact pinned parameter at most once.")
    if set(parameter_ids).intersection(row.parameter_id for row in retain):
        raise OrderConflict("An existing observation occupies a requested parameter.")
    rules = list(result.test_version.reference_rules.filter(
        kind=LabReferenceRule.Kind.REFERENCE, approved_at__isnull=False, approved_by__isnull=False))
    result.revision += 1
    result.updated_by = request.user
    result.save(update_fields=["revision", "updated_by"])
    observations = []
    links = []
    for prior in retain:
        copied = LabObservation(
            result_set=result, generation=result.revision, parameter_id=prior.parameter_id,
            analyzer_candidate_id=prior.analyzer_candidate_id, value_type=prior.value_type,
            availability=prior.availability, unavailable_reason=prior.unavailable_reason,
            numeric_value=prior.numeric_value, numeric_literal=prior.numeric_literal, coded_value=prior.coded_value,
            text_value=prior.text_value, unit_id=prior.unit_id, reference_status=prior.reference_status,
            reference_rule_id=prior.reference_rule_id, created_by_id=prior.created_by_id, updated_by=request.user,
        )
        observations.append(copied)
        links.extend(LabObservationSample(result_set=result, observation=copied, assignment_id=link.assignment_id,
                                          created_by_id=link.created_by_id, updated_by=request.user)
                     for link in prior.sample_links.all())
    for row in rows:
        ids = row["sample_assignment_ids"]
        if len(ids) != len(set(ids)) or not set(ids) <= pinned.keys():
            raise ValidationError("Choose distinct accepted assignments from this result's pinned specimen context.")
        sample_rows = [pinned[key] for key in ids]
        observation = _make_observation(result, parameters[row["parameter_id"]], row, sample_rows, rules, request.user)
        if sources is not None:
            observation.analyzer_candidate = sources[row["parameter_id"]]
        observations.append(observation)
        links.extend(LabObservationSample(result_set=result, observation=observation, assignment=sample,
                                          created_by=request.user, updated_by=request.user) for sample in sample_rows)
    LabObservation.objects.bulk_create(observations)
    LabObservationSample.objects.bulk_create(links)
    _audit(request, order, result, "updated", number=result.number, revision=result.revision, count=len(observations))
    return result


@transaction.atomic
def edit_result(request, result_id, expected_revision, rows):
    order, result, pinned = _working(request, result_id, expected_revision)
    if result.test_version.test.specialty:
        raise OrderConflict("Enter this result on the microbiology and histopathology screen.")
    imported = list(result.observations.filter(generation=result.revision, analyzer_candidate__isnull=False)
                    .prefetch_related("sample_links"))
    return write_observation_generation(request, order, result, pinned, rows, retain=imported)


@transaction.atomic
def submit_result(request, result_id, expected_revision):
    order, result, _ = _working(request, result_id, expected_revision)
    rows = result.observations.filter(generation=result.revision)
    reported = set(rows.values_list("parameter_id", flat=True))
    required = set(result.test_version.parameters.filter(required=True).values_list("pk", flat=True))
    if not reported or not required <= reported:
        raise ValidationError("Record every required parameter or its approved unavailable reason before submission.")
    if result.test_version.test.specialty:
        from apps.microbiology.selectors import finding_for
        if finding_for(result) is None:
            raise ValidationError("Save the culture or histopathology findings before submission.")
    result.state = LabResultSet.State.SUBMITTED
    result.submitted_by = request.user
    result.submitted_at = timezone.now()
    result.updated_by = request.user
    result.save(update_fields=["state", "submitted_by", "submitted_at", "updated_by"])
    _audit(request, order, result, "submitted", number=result.number, revision=result.revision)
    return result


def invalidate_sample_results(request, specimen, event):
    from .report_services import invalidate_reports
    from .critical_services import record_validity
    from .models import LabCriticalEvent

    rows = LabResultSet.objects.filter(
        invalidated_by__isnull=True, sample_links__observation__isnull=True,
        sample_links__assignment__specimen=specimen,
    ).order_by("pk").distinct()
    for result in rows:
        result.invalidated_by = event
        result.updated_by = request.user
        result.save(update_fields=["invalidated_by", "updated_by"])
        record_validity(request, result, LabCriticalEvent.Kind.INVALIDATED, specimen_event=event)
        invalidate_reports(request, result, event)
        _audit(request, specimen.order, result, "specimen_invalidated", number=result.number, revision=result.revision)
        if result.state != LabResultSet.State.WORKING:
            _audit(request, specimen.order, result, "review_invalidated", number=result.number,
                   revision=result.revision, review_version=result.review_version)
