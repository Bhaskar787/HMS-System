"""Rules for entering culture and histopathology findings into the laboratory's own result."""
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.core.audit import record_security_event
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.laboratory.models import LabResultSet
from apps.laboratory.order_services import OrderConflict
from apps.laboratory.result_services import _working, create_result, write_observation_generation

from .models import Antibiotic, CultureFinding, HistologyFinding, Isolate, Organism, Susceptibility, TissueBlock
from .selectors import AUTHORIZED, CULTURE, HISTOPATHOLOGY, STAGE, finding_for

LISTS = {"organism": Organism, "antibiotic": Antibiotic}
COUNCILS = {"Pathologist": PractitionerProfile.Council.NMC, "Lab technologist": PractitionerProfile.Council.NHPC}
FollowUp = LabResultSet.FollowUp
LINE_LENGTH = 1000
MORE = "... (the full text is in the report file)"


def _audit(request, facility, action, row, **metadata):
    record_security_event(request=request, actor=request.user, facility=facility, action=f"microbiology.{action}",
                          result="success", resource_type=row._meta.label_lower, resource_id=row.pk, metadata=metadata)


# ---------------------------------------------------------------- the hospital's own lists

@transaction.atomic
def add_entry(request, facility, kind, *, code, name):
    try:
        with transaction.atomic():
            row = LISTS[kind].objects.create(facility=facility, code=code, name=name, created_by=request.user,
                                             updated_by=request.user)
    except IntegrityError as error:
        raise OrderConflict(f"This {kind} code is already in use.") from error
    _audit(request, facility, f"{kind}_added", row)
    return row


@transaction.atomic
def set_entry_active(request, facility, kind, entry_id, is_active):
    row = LISTS[kind].objects.select_for_update().get(pk=entry_id, facility=facility)
    row.is_active, row.updated_by = is_active, request.user
    row.save(update_fields=["is_active", "updated_by", "updated_at"])
    _audit(request, facility, f"{kind}_{'restored' if is_active else 'retired'}", row)
    return row


def practitioners(facility, role):
    """Staff who hold this laboratory role today with a current council registration."""
    today = timezone.localdate()
    holders = RoleAssignment.objects.filter(
        facility=facility, group__name=role, revoked_at__isnull=True, valid_from__lte=today,
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
    return PractitionerProfile.objects.filter(
        council=COUNCILS[role], staff__facility=facility, staff__status=StaffProfile.Status.ACTIVE,
        staff__user__is_active=True, staff__user_id__in=holders.values("user_id"),
    ).filter(Q(valid_until__isnull=True) | Q(valid_until__gte=today)).exclude(
        registration_no="").select_related("staff").order_by("staff__full_name")


# ---------------------------------------------------------------- results

def follow_up_kind(item) -> str:
    """What a new result means while an earlier authorized one is still current."""
    current = item.result_sets.filter(state=AUTHORIZED, invalidated_by__isnull=True).order_by("-number").first()
    if current is None:
        return ""
    finding = finding_for(current)
    preliminary = isinstance(finding, CultureFinding) and finding.stage == STAGE.PRELIMINARY
    return FollowUp.UPDATE if preliminary else FollowUp.AMENDMENT


def start_result(request, item_id, expected_revision):
    """First entry, a correction, the next culture reading or an amendment: the laboratory decides
    which from the results already there."""
    return create_result(request, item_id, expected_revision, specialist=True)


def _line(text):
    return text if len(text) <= LINE_LENGTH else text[:LINE_LENGTH - len(MORE)].rstrip() + MORE


def _active(model, facility, ids, what, already_used):
    rows = {row.pk: row for row in model.objects.filter(facility=facility, pk__in=ids)}
    # A retired entry stays usable for the result that already names it.
    if set(ids) - rows.keys() or any(not row.is_active and row.pk not in already_used for row in rows.values()):
        raise ValidationError(f"Choose every {what} from the hospital's current list.")
    return rows


def _previous(result):
    """The finding this result starts from: its own last save, or the result it follows."""
    return finding_for(result) or (finding_for(result.supersedes) if result.supersedes_id else None)


def _culture(request, facility, result, data):
    stage, growth, isolates = data["stage"], data["growth"], data["isolates"]
    if result.follow_up == FollowUp.AMENDMENT and stage != STAGE.FINAL:
        raise ValidationError("An amended final result must itself be final.")
    if growth == CultureFinding.Growth.NO_GROWTH and isolates:
        raise ValidationError("A culture with no growth cannot list organisms.")
    if growth == CultureFinding.Growth.GROWTH and stage == STAGE.FINAL and not isolates:
        raise ValidationError("Name at least one organism before marking a culture with growth as final.")
    for isolate in isolates:
        tested = [row["antibiotic_id"] for row in isolate["susceptibilities"]]
        if len(set(tested)) != len(tested):
            raise ValidationError("List each antibiotic once per organism.")
    previous = _previous(result)
    before = list(previous.isolates.all()) if previous else []
    organisms = _active(Organism, facility, {row["organism_id"] for row in isolates}, "organism",
                        {row.organism_id for row in before})
    antibiotics = _active(Antibiotic, facility,
                          {item["antibiotic_id"] for row in isolates for item in row["susceptibilities"]}, "antibiotic",
                          {item.antibiotic_id for row in before for item in row.susceptibilities.all()})

    label = STAGE(stage).label
    if growth == CultureFinding.Growth.NO_GROWTH:
        summary = f"{label}: no growth"
    else:
        summary = f"{label}: growth of " + (", ".join(organisms[row["organism_id"]].name for row in isolates)
                                            or "an organism not yet identified")

    def save(common):
        finding = CultureFinding.objects.create(stage=stage, growth=growth, comment=data["comment"], **common["finding"])
        for position, row in enumerate(isolates, 1):
            isolate = Isolate.objects.create(finding=finding, organism=organisms[row["organism_id"]], position=position,
                                             quantity=row["quantity"], **common["record"])
            for item in row["susceptibilities"]:
                Susceptibility.objects.create(isolate=isolate, antibiotic=antibiotics[item["antibiotic_id"]],
                                              result=item["result"], **common["record"])
        return finding
    return summary, save


def _histology(request, facility, result, data):
    numbers = [row["number"] for row in data["blocks"]]
    if len(set(numbers)) != len(numbers):
        raise ValidationError("List each block number once.")
    pathologist = practitioners(facility, "Pathologist").filter(pk=data["reported_by_id"]).first()
    if pathologist is None:
        raise ValidationError("Choose the pathologist who read the slides.")

    def save(common):
        finding = HistologyFinding.objects.create(
            reported_by=pathologist, **{key: data[key] for key in ("gross", "microscopy", "diagnosis")}, **common["finding"])
        for position, row in enumerate(data["blocks"], 1):
            TissueBlock.objects.create(finding=finding, position=position, **row, **common["record"])
        return finding
    return f"Diagnosis: {data['diagnosis']}", save


KINDS = {CULTURE: _culture, HISTOPATHOLOGY: _histology}


@transaction.atomic
def save_finding(request, result_id, expected_revision, kind, data):
    """Write a new revision of a result still being entered. Earlier saves stay on record."""
    order, result, pinned = _working(request, result_id, expected_revision)
    if result.test_version.test.specialty != kind:
        raise ValidationError("These findings belong to a different kind of test.")
    amending = result.follow_up == FollowUp.AMENDMENT
    if amending != bool(data["amendment_reason"]):
        raise ValidationError("Give the reason for amending the final result." if amending
                              else "Only an amendment of a final result carries a reason.")
    summary, save = KINDS[kind](request, order.facility, result, data)
    parameter = result.test_version.parameters.get()
    write_observation_generation(request, order, result, pinned, [{
        "parameter_id": parameter.pk, "text_value": _line(summary), "sample_assignment_ids": list(pinned),
    }], retain=[])
    record = {"facility": order.facility, "created_by": request.user, "updated_by": request.user}
    finding = save({"record": record, "finding": {
        **record, "result_set": result, "generation": result.revision, "amendment_reason": data["amendment_reason"]}})
    _audit(request, order.facility, "finding_saved", finding, revision=result.revision)
    return result
