"""Read-only questions about operations, for this app and for others."""
from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from apps.identity.access import department_for_request, user_has_permission
from apps.ipd.models import Admission
from apps.ipd.selectors import last_stays, patient_row, place
from apps.patients.selectors import authorized_patients
from apps.stores.models import StockBatch

from .models import ChecklistLine, Implant, Operation, OperationConsent, Procedure, Stage, Theatre, TheatreChargeRule

NOTE_FIELDS = ("performed", "findings", "technique", "specimens", "blood_loss", "complications", "plan")


def charge_rule(facility):
    """The hospital's current choice, or None until it has made one."""
    return TheatreChargeRule.objects.filter(facility=facility).first()


def missing_setup(facility) -> list[str]:
    """What the hospital must still decide before its first booking."""
    stages = set(ChecklistLine.objects.filter(facility=facility, is_active=True).values_list("stage", flat=True))
    return [
        *([] if charge_rule(facility) else ["how theatre time is counted"]),
        *([] if Theatre.objects.filter(facility=facility, is_active=True).exists() else ["a theatre"]),
        *([] if Procedure.objects.filter(facility=facility, is_active=True).exists() else ["a procedure"]),
        *[f"checklist lines for \"{stage.label}\"" for stage in Stage if stage not in stages],
    ]


def open_admission(patient):
    return Admission.objects.filter(patient=patient, status=Admission.Status.ADMITTED).first()


def pre_op_record(operation):
    """The pre-op checklist done for the current booking, if any."""
    return operation.checklists.filter(stage=Stage.PRE_OP, booking_version=operation.booking_version).first()


def consent_problem(operation) -> str:
    """Why the operation may not go on for want of consent, or an empty string."""
    consent = operation.consents.first()
    if consent is None:
        return "Record the patient's consent first."
    if consent.kind == OperationConsent.Kind.REFUSED:
        return "Consent was refused or withdrawn."
    if consent.kind == OperationConsent.Kind.GIVEN and operation.anaesthetist_id and not consent.covers_anaesthesia:
        return "The consent does not cover anaesthesia. Record a consent that does."
    return ""


# ---------------------------------------------------------------- questions from other modules

def module_blocker(facility) -> str:
    """Why the module cannot be switched off now, or an empty string."""
    count = Operation.objects.filter(facility=facility).exclude(status__in=Operation.CLOSED).count()
    return f"The operating theatre cannot be disabled while {count} operations are booked or not finished." if count else ""


def in_theatre_department(patient) -> bool:
    return Operation.objects.filter(patient=patient, status__in=(*Operation.IN_THEATRE, Operation.Status.RECOVERY)).exists()


def merge_rows(patient_ids) -> dict:
    """The theatre records a patient merge must hold still, locked without waiting."""
    operations = Operation.objects.filter(patient_id__in=patient_ids)
    unsigned = operations.filter(status=Operation.Status.COMPLETED).filter(Q(note__isnull=True) | Q(note__signed_at__isnull=True))
    return {
        "operations": list(operations.select_for_update(nowait=True, of=("self",)).order_by("pk")
                           .values("id", "status", "updated_at")),
        "unsigned_operation_notes": list(unsigned.order_by("pk").values("id")),
    }


def merge_blockers(rows) -> list[str]:
    blockers = []
    if any(row["status"] not in Operation.CLOSED for row in rows["operations"]):
        blockers.append("An operation is booked or not finished.")
    if rows["unsigned_operation_notes"]:
        blockers.append("A past operation still needs its signed note.")
    return blockers


# ---------------------------------------------------------------- lists

def visible_operations(request, facility, codes=("ot.read",)):
    """Operations whose patient the caller may see under the shared privacy rules. Staff who hold
    the permission in one department only see that department's operations."""
    operations = Operation.objects.filter(facility=facility, patient__in=authorized_patients(request, facility))
    if not any(user_has_permission(request.user, code, facility=facility) for code in codes):
        operations = operations.filter(department=department_for_request(request))
    return operations.select_related(
        "patient", "department", "procedure", "theatre", "surgeon__staff", "anaesthetist__staff", "charge_rule")


def in_view(operations, *, day=None, search=""):
    """One day's list with everything not finished before it, or a search by number, UHID or name."""
    if search:
        return operations.filter(Q(number__iexact=search) | Q(patient__uhid__iexact=search)
                                 | Q(patient__name__icontains=search)).order_by("-created_at")
    start = timezone.make_aware(datetime.combine(day, time.min))
    end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))
    return operations.filter(
        Q(starts_at__gte=start, starts_at__lt=end) | Q(status=Operation.Status.POSTPONED)
        | Q(status__in=(*Operation.IN_THEATRE, Operation.Status.RECOVERY))
        | Q(status=Operation.Status.BOOKED, starts_at__lt=start)).order_by("starts_at", "created_at")


def operation_rows(operations) -> list[dict]:
    operations = list(operations)
    admissions = {row.patient_id: row for row in Admission.objects.filter(
        patient__in=[row.patient_id for row in operations], status=Admission.Status.ADMITTED)}
    stays = last_stays(admissions.values())
    return [{
        "id": row.pk, "number": row.number, "status": row.status, "urgency": row.urgency, "patient": patient_row(row.patient),
        "procedure": row.procedure.name, "side": row.side, "department_name": row.department.name,
        "theatre_id": row.theatre_id, "theatre": row.theatre.name, "surgeon_id": row.surgeon_id,
        "surgeon_name": row.surgeon.staff.full_name, "anaesthetist_id": row.anaesthetist_id,
        "anaesthetist_name": row.anaesthetist.staff.full_name if row.anaesthetist else "", "anaesthesia": row.anaesthesia,
        "starts_at": row.starts_at, "ends_at": row.ends_at,
        "bed": place(stays[admissions[row.patient_id].pk].bed) if row.patient_id in admissions else None,
    } for row in operations]


def checklist_lines(facility):
    return ChecklistLine.objects.filter(facility=facility, is_active=True)


# ---------------------------------------------------------------- implants

def stock_batches(facility, query):
    """Implants in the hospital's stores, for the implant form."""
    return StockBatch.objects.filter(
        Q(item__name__icontains=query) | Q(batch_no__icontains=query) | Q(serial_no__icontains=query),
        facility=facility, item__category="implant", item__is_active=True).select_related("item").order_by("item__name")[:20]


def recall(request, facility, query) -> dict:
    """Every implant whose batch or serial number contains the text. Patients the caller may not
    see are counted, not named: a recall must never look complete when it is not. A patient whose
    record was merged is shown under the record that is in use."""
    found = Implant.objects.filter(
        Q(batch_no__icontains=query) | Q(serial_no__icontains=query), facility=facility, correction__isnull=True, quantity__gt=0,
    ).select_related("operation__patient__merged_into", "operation__surgeon__staff").order_by("-operation__entered_at")
    visible = authorized_patients(request, facility)
    if not user_has_permission(request.user, "ot.recall", facility=facility):
        visible = visible.filter(operations__department=department_for_request(request))
    visible = set(visible.values_list("pk", flat=True)) if found else set()
    rows, hidden = [], 0
    for row in found:
        patient = row.operation.patient.merged_into or row.operation.patient
        if patient.pk not in visible:
            hidden += 1
            continue
        rows.append({
            "id": row.pk, "operation_id": row.operation_id, "operation_number": row.operation.number,
            "operated_at": row.operation.entered_at, "surgeon_name": row.operation.surgeon.staff.full_name,
            "patient": patient_row(patient), "name": row.name, "manufacturer": row.manufacturer, "batch_no": row.batch_no,
            "serial_no": row.serial_no, "expiry_date": row.expiry_date, "body_site": row.body_site, "quantity": row.quantity,
        })
    return {"implants": rows, "hidden_count": hidden}
