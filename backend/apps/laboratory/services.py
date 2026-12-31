from collections import defaultdict

from django.db import transaction
from django.db.models import F, Max, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework.exceptions import APIException, PermissionDenied, ValidationError

from apps.core.audit import record_security_event
from apps.core.models import Department
from apps.scheduling.services import _share_lock

from .authorization import APPROVE, CONFIGURE, authorize
from .models import (
    LabCategory, LabPanelMember, LabParameter, LabReferenceRule, LabSpecimenRequirement,
    LabTest, LabTestVersion, LabUnit,
)
from .selectors import performing_departments


class CatalogueConflict(APIException):
    status_code = 409
    default_detail = "Catalogue state changed. Reload and try again."


def _audit(request, facility, action, row, **metadata):
    record_security_event(
        request=request, actor=request.user, facility=facility, action=f"laboratory.catalogue.{action}",
        resource_type=row._meta.label_lower, resource_id=row.pk, result="success", metadata=metadata,
    )


def _create_code_record(model, facility, data):
    if model.objects.filter(facility=facility, code=data["code"]).exists():
        raise CatalogueConflict("This code is already in use at the facility.")
    return model.objects.create(facility=facility, **data)


@transaction.atomic
def create_master(request, model, data):
    facility, _ = authorize(request, CONFIGURE, lock=True)
    row = _create_code_record(model, facility, data)
    _audit(request, facility, "configuration_created", row)
    return row


def _revision(row, expected_revision):
    if row.revision != expected_revision:
        raise CatalogueConflict()


@transaction.atomic
def edit_master(request, model, row_id, expected_revision, data):
    facility, _ = authorize(request, CONFIGURE, lock=True)
    row = get_object_or_404(model.objects.select_for_update(), pk=row_id, facility=facility)
    _revision(row, expected_revision)
    references = (LabTestVersion.objects.filter(category=row) if model is LabCategory
                  else LabParameter.objects.filter(unit=row))
    if references.exists():
        raise CatalogueConflict("This master is referenced by a definition. Create a replacement code.")
    for field, value in data.items():
        setattr(row, field, value)
    row.revision += 1
    row.save(update_fields=[*data, "revision"])
    _audit(request, facility, "configuration_modified", row, revision=row.revision)
    return row


def _verify_unique(rows, field, message):
    keys = [row[field] for row in rows]
    if len(set(keys)) != len(keys):
        raise ValidationError(message)


def _route(facility, department_id, *, lock=True):
    if lock:
        department = Department.objects.filter(pk=department_id, facility=facility).first()
        if department:
            _share_lock(Department, department.pk)
    if not performing_departments(facility).filter(pk=department_id).exists():
        raise ValidationError("Select an eligible performing laboratory department.")


def _panel_members(facility, version, members):
    _verify_unique(members, "position", "Panel member positions must be unique.")
    ids = [row["member_version_id"] for row in members]
    versions = LabTestVersion.objects.filter(pk__in=ids, test__facility=facility).select_related("test")
    by_id = {item.pk: item for item in versions}
    test_ids = set()
    for row in members:
        member = by_id.get(row["member_version_id"])
        if (member is None or member.test.kind != LabTest.Kind.SINGLE or member.test_id == version.test_id
                or member.department_id != version.department_id or not member.published_at or member.test.specialty
                or (member.effective_until is not None and member.effective_until <= timezone.localdate())):
            raise ValidationError("Panel members must pin published individual tests in the same performing lab.")
        if member.test_id in test_ids:
            raise ValidationError("A panel cannot contain multiple versions of the same test.")
        test_ids.add(member.test_id)


def _validate_parameters(facility, parameters):
    _verify_unique(parameters, "code", "Parameter codes must be unique.")
    _verify_unique(parameters, "position", "Parameter positions must be unique.")
    unit_ids = {row["unit_id"] for row in parameters if row["unit_id"] is not None}
    if LabUnit.objects.filter(facility=facility, pk__in=unit_ids).count() != len(unit_ids):
        raise ValidationError("Select units from the active facility.")
    for row in parameters:
        values = row["allowed_values"]
        decimal = row["value_type"] == LabParameter.ValueType.DECIMAL
        coded = row["value_type"] == LabParameter.ValueType.CODED
        if decimal != (row["precision"] is not None) or (not decimal and row["unit_id"]):
            raise ValidationError("Precision is required for decimal parameters. Units are allowed only on decimals.")
        if coded != bool(values) or len(values) != len(set(values)):
            raise ValidationError("Coded parameters require distinct allowed values. Other types cannot have coded values.")


def _validate_references(parameters, requirements, rules):
    parameters = {row["code"]: row for row in parameters}
    requirements = {row["code"]: row for row in requirements}
    groups = defaultdict(list)
    for row in rules:
        parameter = parameters.get(row["parameter_code"])
        specimen = requirements.get(row["specimen_code"])
        if parameter is None or specimen is None:
            raise ValidationError("Reference rules must use a parameter and specimen requirement in the same definition.")
        if row["unit_id"] != parameter["unit_id"] or row["method"] != specimen["method"]:
            raise ValidationError("Reference rule method and unit must match its specimen and parameter.")
        start, end = row["effective_from"], row["effective_until"]
        if end is not None and end <= start:
            raise ValidationError("Reference rule end must follow its start.")
        lower, upper = row["lower"], row["upper"]
        if lower is not None and upper is not None and (
            lower > upper or (lower == upper and not (row["lower_inclusive"] and row["upper_inclusive"]))
        ):
            raise ValidationError("The reference rule has an empty or reversed boundary.")
        values = row["coded_values"]
        if parameter["value_type"] == LabParameter.ValueType.DECIMAL:
            if (lower is None and upper is None) or values:
                raise ValidationError("Decimal rules require one or two bounds and no coded values.")
        elif (parameter["value_type"] != LabParameter.ValueType.CODED or lower is not None or upper is not None
              or not values or len(set(values)) != len(values) or not set(values) <= set(parameter["allowed_values"])):
            raise ValidationError("Qualitative rules require distinct allowed parameter values and no numeric bounds.")
        key = (parameter["code"], specimen["specimen_type"], row["method"], row["kind"])
        groups[key].append((start, end))

    for periods in groups.values():
        periods.sort(key=lambda period: period[0])
        for (_, previous_end), (start, _) in zip(periods, periods[1:]):
            if previous_end is None or previous_end > start:
                raise ValidationError("Reference rules overlap for the same parameter, specimen type, method and rule kind.")


def _specialty_parameter(test, parameters):
    """The structured result is entered in microbiology; the laboratory result carries one text line."""
    parameters = parameters or [{
        "code": "REPORT", "name": f"{test.get_specialty_display()} result", "position": 1, "required": True,
        "value_type": LabParameter.ValueType.TEXT, "unit_id": None, "precision": None, "allowed_values": [],
    }]
    if (len(parameters) != 1 or parameters[0]["value_type"] != LabParameter.ValueType.TEXT
            or not parameters[0]["required"]):
        raise ValidationError("A culture or histopathology test has exactly one required text parameter.")
    return parameters


def _save_definition(request, facility, version, data):
    laboratory_test = version.test
    fields = dict(data)
    members = fields.pop("members")
    parameters = fields.pop("parameters")
    requirements = fields.pop("specimen_requirements")
    rules = fields.pop("reference_rules")
    for field, value in fields.items():
        setattr(version, field, value)
    if not LabCategory.objects.filter(pk=version.category_id, facility=facility).exists():
        raise ValidationError("Select a category from the active facility.")
    _route(facility, version.department_id)
    if laboratory_test.kind == LabTest.Kind.PANEL:
        if parameters or requirements or rules or version.method:
            raise ValidationError("A panel uses its individual members' clinical definitions.")
        _panel_members(facility, version, members)
    elif members:
        raise ValidationError("An individual test cannot contain panel members.")
    if laboratory_test.specialty:
        parameters = _specialty_parameter(laboratory_test, parameters)
    _validate_parameters(facility, parameters)
    _verify_unique(requirements, "code", "Specimen requirement codes must be unique.")
    for requirement in requirements:
        requirement["method"] = requirement["method"] or version.method
        if version.method and requirement["method"] != version.method:
            raise ValidationError("Specimen requirement method must match the test method.")
    _validate_references(parameters, requirements, rules)

    creating = version._state.adding
    actor_id = request.user.pk
    if creating:
        version.created_by_id = actor_id
    else:
        version.revision += 1
        # References protect dependent rows. Remove them first while the version is still draft.
        version.reference_rules.all().delete()
        version.parameters.all().delete()
        version.specimen_requirements.all().delete()
        version.members.all().delete()
    version.updated_by_id = actor_id
    version.draft_contributors = sorted(set(version.draft_contributors) | {actor_id})
    version.save()
    audit_fields = {"version": version, "created_by_id": actor_id, "updated_by_id": actor_id}
    LabPanelMember.objects.bulk_create(LabPanelMember(**audit_fields, **row) for row in members)
    saved_parameters = LabParameter.objects.bulk_create(LabParameter(**audit_fields, **row) for row in parameters)
    saved_specimens = LabSpecimenRequirement.objects.bulk_create(
        LabSpecimenRequirement(**audit_fields, **row) for row in requirements)
    parameters_by_code = {parameter.code: parameter.pk for parameter in saved_parameters}
    specimens_by_code = {specimen.code: specimen.pk for specimen in saved_specimens}
    for row in rules:
        rule = dict(row)
        rule["parameter_id"] = parameters_by_code[rule.pop("parameter_code")]
        rule["specimen_id"] = specimens_by_code[rule.pop("specimen_code")]
        LabReferenceRule.objects.create(**audit_fields, **rule)
    _audit(request, facility, "draft_created" if creating else "draft_modified", version,
           revision=version.revision)
    return version


@transaction.atomic
def create_test(request, data):
    facility, _ = authorize(request, CONFIGURE, lock=True)
    if data["specialty"] and data["kind"] != LabTest.Kind.SINGLE:
        raise ValidationError("A culture or histopathology test cannot be a panel.")
    test = _create_code_record(LabTest, facility, {key: data[key] for key in ("code", "kind", "specialty")})
    _audit(request, facility, "test_created", test)
    return _save_definition(request, facility, LabTestVersion(test=test, number=1), data["draft"])


@transaction.atomic
def create_draft(request, test_id, data):
    facility, _ = authorize(request, CONFIGURE, lock=True)
    test = get_object_or_404(LabTest, pk=test_id, facility=facility)
    number = test.versions.aggregate(last=Max("number"))["last"] or 0
    return _save_definition(request, facility, LabTestVersion(test=test, number=number + 1), data)


def _locked_version(request, permission, version_id, expected_revision):
    facility, _ = authorize(request, permission, lock=True)
    rows = LabTestVersion.objects.select_for_update(of=("self",)).select_related("test").filter(test__facility=facility)
    version = get_object_or_404(rows, pk=version_id)
    _revision(version, expected_revision)
    return facility, version


@transaction.atomic
def edit_draft(request, version_id, expected_revision, data):
    facility, version = _locked_version(request, CONFIGURE, version_id, expected_revision)
    if version.published_at:
        raise CatalogueConflict("Published definitions are immutable. Create a new draft.")
    return _save_definition(request, facility, version, data)


def _validate_publication(facility, version, start, end):
    if start < timezone.localdate() or (end is not None and end <= start):
        raise ValidationError("Use a current or future start and an exclusive end after the start.")
    _route(facility, version.department_id)
    overlapping = version.test.versions.filter(published_at__isnull=False).filter(
        Q(effective_until__isnull=True) | Q(effective_until__gt=start)).exclude(effective_from=F("effective_until"))
    if end is not None:
        overlapping = overlapping.filter(effective_from__lt=end)
    if overlapping.exists():
        raise CatalogueConflict("The effective period overlaps a published definition.")

    if version.test.kind == LabTest.Kind.SINGLE:
        if not version.parameters.exists() or not version.specimen_requirements.filter(required=True).exists():
            raise ValidationError("An individual test needs parameters and at least one required specimen.")
        return
    members = list(version.members.select_related("member_version__test"))
    if not any(member.required for member in members):
        raise ValidationError("A panel needs at least one required member.")
    for row in members:
        member = row.member_version
        if (not member.published_at or member.effective_from > start
                or (member.effective_until is not None and (end is None or member.effective_until < end))
                or member.test.kind != LabTest.Kind.SINGLE or member.test.facility_id != facility.pk
                or member.department_id != version.department_id):
            raise CatalogueConflict("Each pinned test must be eligible for the entire panel effective period.")


@transaction.atomic
def publish(request, version_id, expected_revision, effective_from, effective_until):
    facility, version = _locked_version(request, APPROVE, version_id, expected_revision)
    if version.published_at:
        raise CatalogueConflict("This definition is already published.")
    if request.user.pk in version.draft_contributors:
        raise PermissionDenied("A draft contributor cannot approve that definition.")
    _validate_publication(facility, version, effective_from, effective_until)
    now = timezone.now()
    version.reference_rules.update(approved_by=request.user, approved_at=now, updated_by=request.user, updated_at=now)
    version.effective_from = effective_from
    version.effective_until = effective_until
    version.published_at = now
    version.published_by = request.user
    version.updated_by = request.user
    version.revision += 1
    version.save()
    _audit(request, facility, "version_published", version, revision=version.revision)
    return version


@transaction.atomic
def retire(request, version_id, expected_revision, effective_until, reason):
    facility, version = _locked_version(request, APPROVE, version_id, expected_revision)
    if not version.published_at or version.retired_at:
        raise CatalogueConflict("Only an unretired published definition can be retired.")
    if (effective_until < max(timezone.localdate(), version.effective_from)
            or (version.effective_until is not None and effective_until >= version.effective_until)):
        raise ValidationError("Retirement must shorten the effective period without backdating it.")
    dependent = LabPanelMember.objects.filter(member_version=version, version__published_at__isnull=False).exclude(
        version__effective_from=F("version__effective_until")).filter(
            Q(version__effective_until__isnull=True) | Q(version__effective_until__gt=effective_until)
    )
    if dependent.exists():
        raise CatalogueConflict("Retire or shorten the dependent published panel before retiring this test.")
    version.effective_until = effective_until
    version.retired_at = timezone.now()
    version.retired_by = request.user
    version.retirement_reason = reason
    version.updated_by = request.user
    version.revision += 1
    version.save()
    _audit(request, facility, "version_retired", version, revision=version.revision, reason_code=reason)
    return version
