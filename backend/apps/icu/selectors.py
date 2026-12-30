"""Read-only questions about intensive care patients."""
from collections import defaultdict
from datetime import datetime, time, timedelta

from django.utils import timezone

from apps.emr.models import Vitals
from apps.emr.selectors import vitals_for_encounter
from apps.ipd.models import Admission, BedStay
from apps.ipd.selectors import admission_rows, visible_admissions

from .models import FlowsheetEntry, IcuUnit, SofaScore

HOUR = timedelta(hours=1)


def current_units(facility):
    return IcuUnit.objects.filter(facility=facility, ended_at__isnull=True).select_related("ward")


def patients_in(facility, units):
    """Admissions now on a bed of these units."""
    return Admission.objects.filter(
        facility=facility, status=Admission.Status.ADMITTED, bed_stays__ended_at__isnull=True,
        bed_stays__bed__room__ward__in=[unit.ward_id for unit in units])


def module_blocker(facility) -> str:
    """Why the module cannot be switched off now, or an empty string."""
    count = patients_in(facility, current_units(facility)).count()
    return f"Intensive care cannot be disabled while {count} patients are in it." if count else ""


def care_recorded(admission) -> bool:
    return admission.icu_entries.exists() or admission.sofa_scores.exists()


def icu_periods(admissions, now) -> dict:
    """admission id -> [(unit, start, end)]: when the bed was in a ward marked ICU or HDU. The end
    is `now` while it goes on."""
    stays = list(BedStay.objects.filter(admission__in=[row.pk for row in admissions]).select_related("bed__room").order_by("started_at"))
    units = defaultdict(list)
    for unit in IcuUnit.objects.filter(ward__in={stay.bed.room.ward_id for stay in stays}).select_related("ward"):
        units[unit.ward_id].append(unit)
    periods = defaultdict(list)
    for stay in stays:
        for unit in units[stay.bed.room.ward_id]:
            start, end = max(stay.started_at, unit.started_at), min(stay.ended_at or now, unit.ended_at or now)
            if start <= end:
                periods[stay.admission_id].append((unit, start, end))
    return periods


def hour_of(value):
    """The start of the clock hour, in hospital time."""
    return timezone.localtime(value).replace(minute=0, second=0, microsecond=0)


def missing_hours(periods, charted, start=None) -> list:
    """Full clock hours spent in the unit in which no vitals were taken. Hours that were only
    partly in the unit, and the hour still running, are not counted."""
    covered = defaultdict(timedelta)
    for _, begin, end in periods:
        hour = hour_of(max(begin, start) if start else begin)
        while hour < end:
            covered[hour] += min(end, hour + HOUR) - max(begin, hour)
            hour += HOUR
    done = {hour_of(value) for value in charted}
    return sorted(hour for hour, length in covered.items() if length >= HOUR and hour not in done)


def census(request, facility) -> list[dict]:
    """Patients in the units now, by bed, with what was last charted."""
    now, units = timezone.now(), {unit.ward_id: unit for unit in current_units(facility)}
    ids = patients_in(facility, units.values()).values("pk")
    admissions = list(visible_admissions(request, facility, ("icu.read",)).filter(pk__in=ids))
    periods, rows = icu_periods(admissions, now), admission_rows(admissions)
    vitals = defaultdict(list)
    for encounter_id, taken_at in Vitals.objects.filter(
            encounter__in=[row["encounter_id"] for row in rows], corrections__isnull=True).values_list("encounter_id", "taken_at"):
        vitals[encounter_id].append(taken_at)
    ids = [row["id"] for row in rows]
    entries, scores = defaultdict(list), {}
    for entry in FlowsheetEntry.objects.filter(admission__in=ids, correction__isnull=True):
        entries[entry.admission_id].append(entry)
    for score in SofaScore.objects.filter(admission__in=ids, correction__isnull=True).order_by("at", "created_at"):
        scores[score.admission_id] = score
    for row in rows:
        charted, own = vitals[row["encounter_id"]], entries[row["id"]]
        row.update(
            unit_kind=units[row["bed"]["ward_id"]].kind, in_unit_since=periods[row["id"]][-1][1],
            last_vitals_at=max(charted, default=None),
            missing_hours=len(missing_hours(periods[row["id"]], charted, start=now - timedelta(hours=24))),
            ventilation=next((entry for entry in reversed(own) if entry.ventilator_mode), None),
            gcs=next((entry for entry in reversed(own) if entry.gcs_eye), None), sofa=scores.get(row["id"]))
    return sorted(rows, key=lambda row: (row["bed"]["ward"], row["bed"]["room"], row["bed"]["code"]))


def flowsheet(admission, day, now) -> dict:
    """One day, hour by hour. Every hour is there, whether or not something was recorded."""
    start = timezone.make_aware(datetime.combine(day, time.min))
    end = timezone.make_aware(datetime.combine(day + timedelta(days=1), time.min))
    periods = icu_periods([admission], now)[admission.pk]
    vitals = list(vitals_for_encounter(admission.encounter_id))
    missing = set(missing_hours(periods, [row.taken_at for row in vitals if not row.corrections.all()]))
    by_hour = {name: defaultdict(list) for name in ("vitals", "entries", "fluids")}
    for row in vitals:
        by_hour["vitals"][hour_of(row.taken_at)].insert(0, row)
    for row in admission.icu_entries.filter(at__gte=start, at__lt=end).select_related("created_by__staff_profile", "correction"):
        by_hour["entries"][hour_of(row.at)].append(row)
    fluids = list(admission.fluids.filter(at__gte=start, at__lt=end).select_related("created_by__staff_profile", "correction"))
    for row in fluids:
        if row.volume_ml and not hasattr(row, "correction"):
            by_hour["fluids"][hour_of(row.at)].append(row)

    def volume(rows, direction):
        return sum(row.volume_ml for row in rows if row.direction == direction)

    hours = []
    for index in range(24):
        hour = hour_of(start + index * HOUR)
        hours.append({
            "hour": hour, "in_unit": any(begin < hour + HOUR and finish > hour for _, begin, finish in periods),
            "is_missing": hour in missing, "vitals": by_hour["vitals"][hour], "entries": by_hour["entries"][hour],
            "intake": volume(by_hour["fluids"][hour], "in"), "output": volume(by_hour["fluids"][hour], "out"),
        })
    counted = [row for rows in by_hour["fluids"].values() for row in rows]
    taken, lost = volume(counted, "in"), volume(counted, "out")
    return {
        "date": day, "now": now, "hours": hours, "missing_in_stay": len(missing), "fluids": fluids,
        "day_total": {"intake": taken, "output": lost, "balance": taken - lost},
        "periods": [{"ward": unit.ward.name, "kind": unit.kind, "started_at": begin,
                     "ended_at": None if finish == now else finish} for unit, begin, finish in periods],
        "sofa": admission.sofa_scores.select_related("created_by__staff_profile", "correction"),
    }
