"""Leaving the ward: checklist, summary, outcome, settlement clearance and gate pass."""
from collections import Counter

from django.db import transaction
from django.utils import timezone

from apps.charges.models import PendingCharge
from apps.charges.services import capture_charge
from apps.core.services import next_number
from apps.platform_ops.outbox import emit_event
from apps.emr import services as emr
from apps.emr.bsdate import bs_year
from apps.identity.selectors import practitioner_for_user
from apps.patients.models import Patient

from .models import (
    Admission, BedChargeRule, ChecklistItem, ChecklistTick, Discharge, DischargeSummary, GatePass, MedicationOrder,
    SettlementClearance, SummaryAddendum, SummaryVersion,
)
from .selectors import SUMMARY_FIELDS, bed_time, checklist_state, settlement_clearance
from .services import (
    CLOCK_TOLERANCE, MODULE, IpdConflict, IpdError, audit, leave_bed, lock_admission, own_practitioner, required,
)

Kind = Discharge.Kind


@transaction.atomic
def tick_checklist(*, facility, admission_id, item_id, done, user, note="", request=None):
    admission = lock_admission(facility, admission_id)
    item = ChecklistItem.objects.filter(pk=item_id, facility=facility, is_active=True).first()
    if item is None:
        raise IpdError("This checklist line is no longer in use.")
    ChecklistTick.objects.create(
        facility=facility, admission=admission, item=item, done=done, note=note.strip(), created_by=user)
    audit(request, user, facility, "ipd.checklist.ticked", "admission", admission.pk, item_id=str(item.pk), done=done)
    return admission


# ---------------------------------------------------------------- summary

def _own_summary(facility, admission_id, user):
    """The treating doctor writes the summary, also after the patient has left."""
    practitioner = own_practitioner(user, facility)
    admission = lock_admission(facility, admission_id, must_be_open=False)
    if admission.status == Admission.Status.CANCELLED:
        raise IpdConflict("This admission was cancelled.")
    if practitioner.pk != admission.encounter.practitioner_id:
        raise IpdError("Only the treating doctor writes the discharge summary.")
    return practitioner, admission, DischargeSummary.objects.select_for_update().filter(admission=admission).first()


def _unsigned(summary, expected_version):
    if summary is not None and summary.signed_at:
        raise IpdConflict("This summary is signed. Add an addendum instead.")
    if expected_version != (summary.version if summary else 0):
        raise IpdConflict("Someone else saved this summary. Reload it first.")


@transaction.atomic
def save_summary(*, facility, admission_id, expected_version, fields, user, request=None):
    _, admission, summary = _own_summary(facility, admission_id, user)
    _unsigned(summary, expected_version)
    summary = summary or DischargeSummary(facility=facility, admission=admission, created_by=user)
    summary.version += 1
    summary.save()
    SummaryVersion.objects.create(
        facility=facility, summary=summary, version=summary.version, created_by=user,
        **{name: (fields.get(name) or "").strip() for name in SUMMARY_FIELDS})
    audit(request, user, facility, "ipd.summary.saved", "admission", admission.pk, version=summary.version)
    return summary


@transaction.atomic
def sign_summary(*, facility, admission_id, expected_version, user, request=None, now=None):
    practitioner, admission, summary = _own_summary(facility, admission_id, user)
    if summary is None:
        raise IpdError("Save the summary before signing it.")
    _unsigned(summary, expected_version)
    content = summary.versions.first()
    if not content.diagnosis or not content.course:
        raise IpdError("Write the diagnosis and the course in hospital before signing.")
    summary.signed_at, summary.signed_by = now or timezone.now(), practitioner
    summary.save(update_fields=["signed_at", "signed_by"])
    audit(request, user, facility, "ipd.summary.signed", "admission", admission.pk, version=summary.version)
    return summary


@transaction.atomic
def add_summary_addendum(*, facility, admission_id, text, user, request=None):
    _, admission, summary = _own_summary(facility, admission_id, user)
    if summary is None or not summary.signed_at:
        raise IpdConflict("Addenda are for a signed summary. Edit the draft instead.")
    SummaryAddendum.objects.create(
        facility=facility, summary=summary, text=required(text, "Write the addendum."), created_by=user)
    audit(request, user, facility, "ipd.summary.addendum_added", "admission", admission.pk)
    return summary


# ---------------------------------------------------------------- outcome

ALLOWED = {
    Kind.DISCHARGE: set(), Kind.REFER: {"referred_to"}, Kind.DEATH: {"died_at"}, Kind.ABSCONDED: {"last_seen_at"},
    Kind.LAMA: {"risks_explained", "signed_by_name", "signed_by_relation"},
}
NOTES = {
    Kind.LAMA: "Write why the patient is leaving.", Kind.REFER: "Write why the patient is referred.",
    Kind.DEATH: "Write the cause of death.", Kind.ABSCONDED: "Write what is known and what was done.",
}


def _outcome_fields(kind, data, admission, now):
    """The fields each way of leaving must have. Anything sent for another kind is refused."""
    extra = sorted(name for name, value in data.items() if value and name not in ALLOWED[kind] | {"note"})
    if extra:
        raise IpdError(f"These details do not belong to this outcome: {', '.join(extra)}.")
    fields = {"note": required(data.get("note"), NOTES[kind]) if kind in NOTES else (data.get("note") or "").strip()}
    if kind == Kind.REFER:
        fields["referred_to"] = required(data.get("referred_to"), "Enter where the patient is referred to.")
    elif kind == Kind.LAMA:
        if not data.get("risks_explained"):
            raise IpdError("Confirm that the risks of leaving were explained.")
        fields.update(
            risks_explained=True, signed_by_name=required(data.get("signed_by_name"), "Enter who signed the form."),
            signed_by_relation=required(data.get("signed_by_relation"), "Enter the signer's relation to the patient."))
    for name, owner, label in (("died_at", Kind.DEATH, "time of death"),
                               ("last_seen_at", Kind.ABSCONDED, "time the patient was last seen")):
        if kind == owner:
            value = data.get(name)
            if value is None:
                raise IpdError(f"Enter the {label}.")
            if value > now or value < admission.admitted_at - CLOCK_TOLERANCE:
                raise IpdError(f"The {label} must be after the admission and not in the future.")
            fields[name] = value
    return fields


def _ready_to_leave(admission, kind):
    """An ordinary discharge waits for the hospital's checklist, and a discharge or referral for
    the signed summary. Nobody is held back when they leave against advice, die or abscond:
    their summary is written afterwards."""
    from apps.ot.selectors import in_theatre_department
    if kind not in (Kind.DEATH, Kind.ABSCONDED) and in_theatre_department(admission.patient):
        raise IpdConflict("The patient is still in the operating theatre or its recovery room.")
    if kind == Kind.DISCHARGE:
        missing = [row["item"].label for row in checklist_state(admission) if row["item"].is_required and not row["done"]]
        if missing:
            raise IpdConflict(f"The discharge checklist is not complete: {'; '.join(missing)}.")
    if kind in (Kind.DISCHARGE, Kind.REFER):
        if not DischargeSummary.objects.filter(admission=admission, signed_at__isnull=False).exists():
            raise IpdConflict("Sign the discharge summary first.")


def bed_time_left(admission, until, *, completed_only=False) -> list[PendingCharge]:
    """Unsaved, unpriced charges, one per bed class, for bed time not charged yet. An interim
    bill has charged the days before it, so later charges carry only the rest."""
    unit = "hours" if admission.charge_rule.unit == BedChargeRule.Unit.HOUR else "days"
    charged, times = Counter(), Counter()
    for code, quantity in PendingCharge.objects.filter(
            facility=admission.facility_id, source_module=MODULE, source_type="admission", source_id=str(admission.pk),
            charge_key__startswith="bed").values_list("service_code", "quantity"):
        charged[code] += quantity
        times[code] += 1
    rows = []
    for bed_class, quantity in bed_time(admission, until, completed_only=completed_only):
        code = f"IPD-BED-{bed_class.code}"
        if quantity > charged[code]:
            rows.append(PendingCharge(
                facility=admission.facility, patient=admission.patient, source_module=MODULE, source_type="admission",
                source_id=str(admission.pk), charge_key=f"bed{times[code] + 1 if times[code] else ''}-{bed_class.code}",
                service_code=code, description=f"Bed, {bed_class.name} ({unit})", quantity=quantity - charged[code], occurred_at=until))
    return rows


def capture_bed_time(admission, until, *, completed_only=False):
    """Charge the bed time not charged yet, in the unit the hospital chose. The caller has the
    admission locked."""
    for row in bed_time_left(admission, until, completed_only=completed_only):
        capture_charge(**{name: getattr(row, name) for name in (
            "facility", "patient", "source_module", "source_type", "source_id", "charge_key", "service_code", "description",
            "quantity", "occurred_at")})


@transaction.atomic
def discharge(*, facility, admission_id, kind, data, user, request=None, now=None):
    """End the admission, once. The treating doctor decides, except that a nurse may also
    record that the patient left against advice or absconded."""
    admission = lock_admission(facility, admission_id)
    now = now or timezone.now()
    practitioner = practitioner_for_user(user, facility)
    treating = practitioner is not None and practitioner.pk == admission.encounter.practitioner_id
    if kind not in (Kind.LAMA, Kind.ABSCONDED) and not treating:
        raise IpdError("Only the treating doctor can record this.")
    fields = _outcome_fields(kind, dict(data), admission, now)
    _ready_to_leave(admission, kind)

    row = Discharge.objects.create(facility=facility, admission=admission, kind=kind, at=now, created_by=user, **fields)
    emr.close_direct_encounter(admission.encounter_id, now=now)
    for order in MedicationOrder.objects.select_for_update().filter(
            admission=admission, status=MedicationOrder.Status.ACTIVE).order_by("pk"):
        order.status, order.stopped_at, order.stopped_by = MedicationOrder.Status.STOPPED, now, user
        order.stop_reason = f"Patient left the ward: {row.get_kind_display().lower()}"
        order.save(update_fields=["status", "stopped_at", "stopped_by", "stop_reason"])
    leave_bed(admission, user=user, request=request, now=now, reason=row.get_kind_display())
    admission.status, admission.closed_at = Admission.Status.DISCHARGED, now
    admission.save(update_fields=["status", "closed_at"])
    if kind == Kind.DEATH and admission.patient.status == Patient.Status.ACTIVE:
        # An unknown patient stays "unknown" until identified (see patients.services.is_deceased).
        admission.patient.status = Patient.Status.DECEASED
        admission.patient.save(update_fields=["status"])
    capture_bed_time(admission, now)
    audit(request, user, facility, "ipd.admission.discharged", "admission", admission.pk, outcome=kind)
    emit_event(facility=facility, event_type="admission.discharged", aggregate_type="admission", aggregate_id=admission.pk, payload={"outcome": kind, "encounter_id": str(admission.encounter_id)})
    return row


# ---------------------------------------------------------------- clearance and gate pass

def _lock_leaver(facility, admission_id):
    admission = lock_admission(facility, admission_id, must_be_open=False)
    if admission.status != Admission.Status.DISCHARGED:
        raise IpdConflict("Record how the admission ended first.")
    if admission.discharge.kind == Kind.ABSCONDED:
        raise IpdConflict("The patient absconded, so there is no gate pass.")
    return admission


@transaction.atomic
def approve_settlement(*, facility, admission_id, reason, user, request=None):
    """The exception: a named person takes responsibility for letting the patient leave with an
    unsettled bill. The debt stays. Not needed, and refused, when the bill is settled."""
    admission = _lock_leaver(facility, admission_id)
    answer = settlement_clearance(admission)
    if answer.is_clear:
        raise IpdConflict("This admission is already cleared.")
    row = SettlementClearance.objects.create(
        facility=facility, admission=admission, created_by=user,
        reason=required(reason, "Write why the patient may leave before the bill is settled."))
    audit(request, user, facility, "ipd.settlement.approved", "admission", admission.pk, basis="exception",
          unbilled=answer.unbilled, due=str(answer.due))
    return row


@transaction.atomic
def issue_gate_pass(*, facility, admission_id, released_to, user, request=None, now=None):
    admission = _lock_leaver(facility, admission_id)
    if GatePass.objects.filter(admission=admission).exists():
        raise IpdConflict("A gate pass was already issued.")
    answer = settlement_clearance(admission)
    if not answer.is_clear:
        raise IpdConflict(f"The bill is not cleared yet: {answer.unbilled} charges are not billed and {answer.due} is due. "
                          "Settle the bill, get credit approved, or ask an authorized person for an exception.")
    released_to = required(released_to, "Enter who is leaving with the patient, or 'self'.")
    year = bs_year(now or timezone.now())
    row = GatePass.objects.create(
        facility=facility, admission=admission, released_to=released_to, created_by=user,
        number=f"GP-{year}-{next_number(scope=facility.code, series_type=f'GP-{year}'):07d}")
    audit(request, user, facility, "ipd.gate_pass.issued", "admission", admission.pk, number=row.number, basis=answer.basis)
    return row
