"""Read-only questions about inpatients, for this app and for others."""
from collections import Counter, defaultdict
from datetime import datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from apps.emergency.selectors import pending_admission_requests
from apps.emr import selectors as emr
from apps.emr.models import Encounter, Vitals
from apps.identity.access import department_for_request, user_has_permission
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.identity.selectors import practitioner_for_user
from apps.patients.selectors import authorized_patients

from .models import (
    Admission, Bed, BedChargeRule, BedReservation, BedStay, ChecklistItem, Discharge, DoseRecord, MedicationOrder, WardNote,
)

SUMMARY_FIELDS = ("diagnosis", "presentation", "course", "treatment", "condition", "medicines", "advice", "follow_up")


def charge_rule(facility):
    """The hospital's current choice, or None until it has made one."""
    return BedChargeRule.objects.filter(facility=facility).first()


def died_on_a_ward(patient) -> bool:
    return Discharge.objects.filter(admission__patient=patient, kind=Discharge.Kind.DEATH).exists()


# ---------------------------------------------------------------- questions from other modules

def module_blocker(facility, module) -> str:
    """Why the module cannot be switched off now, or an empty string."""
    admitted = Admission.objects.filter(facility=facility, status=Admission.Status.ADMITTED)
    if module == "ipd":
        held = BedReservation.objects.filter(facility=facility, status=BedReservation.Status.ACTIVE).count()
        if admitted.exists() or held:
            return f"Inpatients cannot be disabled while {admitted.count()} patients are admitted and {held} beds are reserved."
    elif MedicationOrder.objects.filter(admission__in=admitted, status=MedicationOrder.Status.ACTIVE).exists():
        return "Nursing cannot be disabled while admitted patients have active medicine orders."
    return ""


def merge_rows(patient_ids) -> dict:
    """The inpatient records a patient merge must hold still, locked without waiting."""
    def locked(rows, *fields):
        return list(rows.select_for_update(nowait=True, of=("self",)).order_by("pk").values("id", "status", "updated_at", *fields))

    admissions = Admission.objects.filter(patient_id__in=patient_ids)
    unfinished = admissions.filter(status=Admission.Status.DISCHARGED).filter(
        Q(summary__isnull=True) | Q(summary__signed_at__isnull=True)
        | (Q(gate_pass__isnull=True) & ~Q(discharge__kind=Discharge.Kind.ABSCONDED)))
    return {
        "admissions": locked(admissions),
        "unfinished_discharges": list(unfinished.order_by("pk").values("id")),
        "bed_reservations": locked(BedReservation.objects.filter(patient_id__in=patient_ids)),
    }


def merge_blockers(rows) -> list[str]:
    blockers = []
    if any(row["status"] == Admission.Status.ADMITTED for row in rows["admissions"]):
        blockers.append("An open admission exists.")
    if rows["unfinished_discharges"]:
        blockers.append("A past admission still needs its signed summary or gate pass.")
    if any(row["status"] == BedReservation.Status.ACTIVE for row in rows["bed_reservations"]):
        blockers.append("A bed is reserved for the patient.")
    return blockers


# ---------------------------------------------------------------- admissions

def visible_admissions(request, facility, codes=("ipd.read",)):
    """Admissions whose patient the caller may see under the shared privacy rules. Staff who
    hold the permission in one department only see that department's admissions."""
    admissions = Admission.objects.filter(facility=facility, patient__in=authorized_patients(request, facility))
    if not any(user_has_permission(request.user, code, facility=facility) for code in codes):
        admissions = admissions.filter(encounter__department=department_for_request(request))
    return admissions.select_related("encounter__practitioner__staff", "encounter__department", "patient")


def last_stays(admissions) -> dict:
    """admission id -> its current bed stay, or the last one."""
    return {stay.admission_id: stay for stay in BedStay.objects.filter(admission__in=[row.pk for row in admissions])
            .select_related("bed__room__ward", "bed_class").order_by("started_at", "created_at")}


def place(bed) -> dict:
    return {"id": bed.pk, "code": bed.code, "room": bed.room.code, "ward_id": bed.room.ward_id, "ward": bed.room.ward.name}


def patient_row(patient) -> dict:
    return {"id": patient.pk, "uhid": patient.uhid, "name": patient.name, "sex": patient.sex, "dob": patient.dob,
            "dob_is_estimated": patient.dob_is_estimated, "status": patient.status}


def admission_rows(admissions) -> list[dict]:
    admissions = list(admissions)
    stays = last_stays(admissions)
    return [{
        "id": row.pk, "encounter_id": row.encounter_id, "number": row.encounter.number, "status": row.status,
        "patient": patient_row(row.patient), "source": row.source, "admitted_at": row.admitted_at, "closed_at": row.closed_at,
        "department_name": row.encounter.department.name, "doctor_id": row.encounter.practitioner_id,
        "doctor_name": row.encounter.practitioner.staff.full_name, "bed": place(stays[row.pk].bed),
        "bed_since": stays[row.pk].started_at, "bed_class": stays[row.pk].bed_class.name,
    } for row in admissions]


def board(request, facility) -> list[dict]:
    """Every bed. Its state is always shown, but the patient is named only to a user who may
    see that patient."""
    codes = ("ipd.read", "ipd.admit")
    allowed = any(user_has_permission(request.user, code, facility=facility, department=department_for_request(request))
                  for code in codes)
    visible = {row.pk: row for row in visible_admissions(request, facility, codes).filter(status=Admission.Status.ADMITTED)} \
        if allowed else {}
    stays = {stay.bed_id: visible.get(stay.admission_id)
             for stay in BedStay.objects.filter(facility=facility, ended_at__isnull=True)}
    patients = authorized_patients(request, facility) if allowed else ()
    held = {row.bed_id: row for row in BedReservation.objects.filter(
        facility=facility, status=BedReservation.Status.ACTIVE, patient__in=patients).select_related("patient")} if allowed else {}
    rows = []
    for bed in Bed.objects.filter(facility=facility).select_related("room__ward", "bed_class").order_by(
            "room__ward__name", "room__code", "code"):
        admission, reservation = stays.get(bed.pk), held.get(bed.pk)
        patient = admission.patient if admission else reservation.patient if reservation else None
        rows.append({
            **place(bed), "room_id": bed.room_id, "bed_class_id": bed.bed_class_id, "bed_class": bed.bed_class.name,
            "status": bed.status, "status_since": bed.status_since, "blocked_reason": bed.blocked_reason,
            "is_active": bed.is_active, "admission_id": admission.pk if admission else None,
            "admission_number": admission.encounter.number if admission else "",
            "patient_id": patient.pk if patient else None, "patient_name": patient.name if patient else "",
            "reservation_note": reservation.note if reservation else "",
        })
    return rows


def doctors(facility):
    today = timezone.localdate()
    return PractitionerProfile.objects.filter(
        staff__facility=facility, staff__status=StaffProfile.Status.ACTIVE, staff__user__is_active=True,
    ).filter(Q(valid_until__isnull=True) | Q(valid_until__gte=today)).filter(
        Q(staff__user__role_assignments__valid_to__isnull=True) | Q(staff__user__role_assignments__valid_to__gte=today),
        staff__user__role_assignments__facility=facility, staff__user__role_assignments__group__name="Doctor",
        staff__user__role_assignments__revoked_at__isnull=True, staff__user__role_assignments__valid_from__lte=today,
    ).select_related("staff").order_by("staff__full_name").distinct()


def admission_sources(facility, patient) -> dict:
    """What this patient can be admitted from. Visit headers only, no clinical content."""
    used = Admission.objects.filter(patient=patient, opd_encounter__isnull=False).exclude(
        status=Admission.Status.CANCELLED).values("opd_encounter_id")
    return {
        "admission_request": pending_admission_requests(facility, [patient]).first(),
        "opd_visits": Encounter.objects.filter(
            facility=facility, patient=patient, encounter_type=Encounter.Type.OPD,
        ).exclude(status=Encounter.Status.CANCELLED).exclude(pk__in=used)
        .select_related("department", "practitioner__staff")[:10],
    }


# ---------------------------------------------------------------- bed time

def _periods(start, end, rule):
    """(start, full end) of every charged period. The first one always counts."""
    begin = start
    while True:
        if rule.unit == BedChargeRule.Unit.DAY_CUTOFF:
            day = timezone.localtime(begin).date()
            finish = timezone.make_aware(datetime.combine(day, time(rule.cutoff_hour)))
            if finish <= begin:
                finish = timezone.make_aware(datetime.combine(day + timedelta(days=1), time(rule.cutoff_hour)))
        else:
            finish = begin + timedelta(hours=1 if rule.unit == BedChargeRule.Unit.HOUR else 24)
        yield begin, finish
        if finish >= end:
            return
        begin = finish


def bed_time(admission, until, *, completed_only=False) -> list[tuple]:
    """[(bed class, number of periods)] under the rule the patient was admitted with. Each
    period is counted once, for one class, even when the patient moved during it.
    `completed_only` leaves out the period still running, whose class may yet change."""
    stays = list(admission.bed_stays.select_related("bed_class"))
    rule, counts, classes = admission.charge_rule, Counter(), {}
    first = rule.move_rule == BedChargeRule.MoveRule.FIRST
    position = -1  # the last stay that had begun, found by walking the stays and periods together
    for begin, full in _periods(admission.admitted_at, until, rule):
        if completed_only and full > until:
            break
        finish = min(full, until)
        while position + 1 < len(stays) and (
                stays[position + 1].started_at <= begin if first else stays[position + 1].started_at < finish):
            position += 1
        held = stays[max(position, 0)].bed_class
        classes[held.pk] = held
        counts[held.pk] += 1
    return [(classes[pk], count) for pk, count in counts.items()]


# ---------------------------------------------------------------- leaving

def checklist_state(admission) -> list[dict]:
    """The active checklist with the newest tick of each line."""
    ticks = {}
    for tick in admission.checklist_ticks.select_related("created_by__staff_profile"):
        ticks.setdefault(tick.item_id, tick)
    return [{"item": item, "tick": ticks.get(item.pk), "done": bool(ticks.get(item.pk) and ticks[item.pk].done)}
            for item in ChecklistItem.objects.filter(facility=admission.facility_id, is_active=True)]


def settlement_clearance(admission):
    """The one question the gate pass asks: may this patient leave, as far as the bill goes?
    Yes when everything is billed and paid, when the rest is approved credit, or when an
    authorized person recorded an exception. See apps.billing.selectors.Settlement."""
    from apps.billing.selectors import settlements
    return settlements(admission.facility, [admission])[admission.pk]


def leaving_rows(request, facility, codes) -> list[dict]:
    """Patients who left the ward and still need clearance or a gate pass. No clinical detail."""
    admissions = visible_admissions(request, facility, codes).filter(
        status=Admission.Status.DISCHARGED, gate_pass__isnull=True,
    ).exclude(discharge__kind=Discharge.Kind.ABSCONDED).select_related("discharge", "clearance__created_by__staff_profile")
    admissions = list(admissions.order_by("closed_at")[:200])
    from apps.billing.selectors import grouped_charges, settlements
    charges, answers = grouped_charges(facility, [row.patient_id for row in admissions]), settlements(facility, admissions)
    return [{**row, "outcome": admission.discharge.kind, "clearance": getattr(admission, "clearance", None),
             "settlement": answers[admission.pk], "charges": charges[admission.patient_id, admission.pk]}
            for row, admission in zip(admission_rows(admissions), admissions)]


def _lines(rows) -> str:
    return "\n".join(row for row in rows if row)


def assemble_summary(admission) -> dict:
    """A first draft from what is recorded. Nothing is interpreted or added; a section with no
    record stays empty for the doctor to write."""
    encounter, day = admission.encounter_id, lambda value: f"{timezone.localtime(value):%Y-%m-%d}"
    vitals = emr.latest_vitals(encounter)
    readings = [] if vitals is None else [
        f"{label} {value}{unit}" for label, value, unit in (
            ("BP", f"{vitals.bp_systolic}/{vitals.bp_diastolic}" if vitals.bp_systolic else None, " mmHg"),
            ("pulse", vitals.pulse, "/min"), ("breaths", vitals.respiratory_rate, "/min"),
            ("temperature", vitals.temperature_c, " °C"), ("SpO2", vitals.spo2, "%")) if value is not None]
    given = Counter(DoseRecord.objects.filter(
        order__admission=admission, outcome=DoseRecord.Outcome.GIVEN, correction__isnull=True).values_list("order_id", flat=True))
    return {
        "diagnosis": _lines(" ".join(filter(None, [row.code_value, row.code_title, row.text]))
                            for row in emr.active_diagnoses(encounter)),
        "presentation": admission.diagnosis,
        "course": _lines(f"{day(note.noted_at)}: {note.text}{f' Plan: {note.plan}' if note.plan else ''}"
                         for note in admission.notes.filter(kind=WardNote.Kind.ROUND, correction__isnull=True)
                         .order_by("noted_at", "created_at")),
        "treatment": _lines(
            f"{order.drug_name} {order.strength} {order.dose}, {order.get_route_display().lower()}, "
            f"{given[order.pk]} dose{'' if given[order.pk] == 1 else 's'} given from {day(order.starts_at)}".replace("  ", " ")
            for order in admission.medication_orders.all() if given[order.pk]),
        "condition": f"Last vitals {timezone.localtime(vitals.taken_at):%Y-%m-%d %H:%M}: {', '.join(readings)}" if readings else "",
        "medicines": _lines(
            f"{item.drug_name} {item.strength} {item.dose}, {item.get_frequency_display().lower()}, "
            f"{item.duration_days} days. {item.instructions}".replace("  ", " ").strip()
            for prescription in emr.prescriptions_for_encounter(encounter) if prescription.status == "issued"
            for item in prescription.items.all()),
        "advice": "", "follow_up": "",
    }


def is_treating_doctor(user, admission) -> bool:
    practitioner = practitioner_for_user(user, admission.facility)
    return practitioner is not None and practitioner.pk == admission.encounter.practitioner_id


# ---------------------------------------------------------------- medicines

def slots(order, start, end):
    """The order's dose times in [start, end), while the order runs."""
    start = max(start, order.starts_at)
    end = min(value for value in (end, order.ends_at, order.stopped_at) if value is not None)
    day, found = timezone.localtime(start).date(), []
    while order.dose_times and day <= timezone.localtime(end).date():
        for text in order.dose_times:
            slot = timezone.make_aware(datetime.combine(day, time.fromisoformat(text)))
            if start <= slot < end:
                found.append(slot)
        day += timedelta(days=1)
    return found


def standing(records):
    """Records that still count: not corrected, and not withdrawn as entered in error."""
    return [row for row in records if not hasattr(row, "correction") and row.outcome != DoseRecord.Outcome.ERROR]


def medication_orders(admissions, **filters):
    return MedicationOrder.objects.filter(admission__in=admissions, **filters).select_related(
        "prescriber__staff", "stopped_by__staff_profile", "item").prefetch_related(
        "doses__created_by__staff_profile", "doses__verified_by__staff_profile", "doses__correction")


def due_slots(order, now):
    """Dose times that have passed with nothing recorded."""
    recorded = {row.scheduled_for for row in standing(order.doses.all())}
    return [slot for slot in slots(order, order.starts_at, now) if slot not in recorded]


def needs_second_nurse(order) -> bool:
    """High-alert by the prescriber's flag, or by the stock item's, whichever says so."""
    return order.is_high_alert or bool(order.item_id and order.item.is_high_alert)


def medication_chart(admission, day, now) -> list[dict]:
    """The MAR for one day: every order with all its records, and that day's dose times."""
    start = timezone.make_aware(datetime.combine(day, time.min))
    end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))
    chart = []
    for order in medication_orders([admission]):
        records = list(order.doses.all())
        by_slot = defaultdict(list)
        for row in standing(records):
            by_slot[row.scheduled_for].append(row)
        chart.append({
            "order": order, "needs_second_nurse": needs_second_nurse(order), "records": records, "record_count": len(records),
            "slots": [{"scheduled_for": slot, "outcome": by_slot[slot][0].outcome if by_slot[slot] else "",
                       "is_due": slot <= now and not by_slot[slot]} for slot in slots(order, start, end)],
            "overdue": [slot for slot in due_slots(order, now) if slot < start],
        })
    return chart


# ---------------------------------------------------------------- nursing

def worklist(request, facility, ward_id=None) -> list[dict]:
    """Admitted patients by bed, with doses waiting and the time of the last vitals."""
    now = timezone.now()
    admissions = list(visible_admissions(request, facility, ("nursing.read",)).filter(status=Admission.Status.ADMITTED))
    rows = admission_rows(admissions)
    if ward_id:
        rows = [row for row in rows if row["bed"]["ward_id"] == ward_id]
    ids = [row["id"] for row in rows]
    due, once = Counter(), Counter()
    for order in medication_orders(ids, status=MedicationOrder.Status.ACTIVE):
        due[order.admission_id] += len(due_slots(order, now))
        if order.schedule == MedicationOrder.Schedule.ONCE and order.starts_at <= now and not standing(order.doses.all()):
            once[order.admission_id] += 1
    vitals = dict(Vitals.objects.filter(encounter__in=[row["encounter_id"] for row in rows]).order_by("taken_at")
                  .values_list("encounter_id", "taken_at"))
    for row in rows:
        row.update(doses_due=due[row["id"]] + once[row["id"]], last_vitals_at=vitals.get(row["encounter_id"]))
    return sorted(rows, key=lambda row: (row["bed"]["ward"], row["bed"]["room"], row["bed"]["code"]))


def fluid_chart(admission, now) -> dict:
    """All entries, with totals that leave out corrected and withdrawn ones."""
    entries = list(admission.fluids.select_related("created_by__staff_profile", "correction"))
    counted = [row for row in entries if row.volume_ml and not hasattr(row, "correction")]

    def totals(rows):
        taken = sum(row.volume_ml for row in rows if row.direction == "in")
        lost = sum(row.volume_ml for row in rows if row.direction == "out")
        return {"intake": taken, "output": lost, "balance": taken - lost}

    return {"entries": entries, "whole_stay": totals(counted),
            "last_24_hours": totals([row for row in counted if row.at > now - timedelta(hours=24)])}
