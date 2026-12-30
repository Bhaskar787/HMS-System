"""Checks before dispensing. Every rule is entered by the facility; none are shipped.

Medicines are free text and catalogue names, so rules match by name (whole words), and by
the facility's own substance groups. The result always says what was NOT checked, because
"no alert" must never read as "safe"."""
import re
from datetime import timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from apps.emr.models import PrescriptionItem
from apps.emr.selectors import latest_vitals

from .models import InteractionRule, PaediatricDoseRule, PatientAllergy, SubstanceGroup

DOSES_PER_DAY = {"OD": 1, "BD": 2, "TDS": 3, "QID": 4, "HS": 1, "STAT": 1}  # SOS has no fixed number
LOOK_BACK_DAYS = 365  # the longest course a prescription line can have


def normalize(text: str) -> str:
    text = re.sub(r"(?<=[^\W\d_])(?=\d)|(?<=\d)(?=[^\W\d_])", " ", (text or "").casefold())
    return " ".join(re.sub(r"[\W_]+", " ", text).split())


def searchable(*names) -> str:
    return " | ".join(f" {normalize(name)} " for name in names if normalize(name))


def named_in(substance: str, text: str) -> bool:
    wanted = normalize(substance)
    return bool(wanted) and f" {wanted} " in text


def patient_and_merged(patient):
    """Records merged into this patient keep their own rows, so look at both."""
    return Q(patient=patient) | Q(patient__merged_into=patient)


def age_in_years(patient, today=None):
    if patient.dob is None:
        return None
    today = today or timezone.localdate()
    return today.year - patient.dob.year - ((today.month, today.day) < (patient.dob.month, patient.dob.day))


def active_allergies(patient):
    return list(PatientAllergy.objects.filter(patient_and_merged(patient), retired_at__isnull=True))


def allergy_status(allergies) -> dict:
    known = [row for row in allergies if not row.none_known]
    if known:
        return {"status": "recorded", "message": f"{len(known)} recorded. Matched to medicines by name and by your substance groups only."}
    if allergies:
        return {"status": "none_known", "message": "The patient was asked and has no known allergies."}
    return {"status": "not_recorded", "message": "No allergy information is recorded for this patient. Ask before dispensing."}


def rule_status(facility) -> dict:
    """What this facility has configured, in words the pharmacist can act on."""
    def describe(count, what, missing):
        if count:
            return {"status": "configured", "message": f"Checked against {what}: {count} on file, matched by name only. No alert does not prove it is safe."}
        return {"status": "not_configured", "message": missing}

    interactions = InteractionRule.objects.filter(facility=facility, retired_at__isnull=True).count()
    doses = PaediatricDoseRule.objects.filter(facility=facility, retired_at__isnull=True).count()
    return {
        "interactions": describe(interactions, "interaction rules", "No interaction rules are set up here. Interactions were NOT checked."),
        "paediatric_dose": describe(doses, "children's dose limits", "No children's dose limits are set up here. Children's doses were NOT checked."),
    }


class _Medicine:
    def __init__(self, label, names, line_id, groups):
        self.label, self.line_id = label, line_id
        text = searchable(*names)
        self.text = " | ".join([text, *(f" {normalize(g.group_name)} " for g in groups if named_in(g.substance, text))])


def _other_medicines(facility, patient, exclude_ids, groups):
    """Everything else the patient should be taking now, from prescriptions issued here."""
    today = timezone.localdate()
    rows = PrescriptionItem.objects.filter(
        Q(prescription__encounter__patient=patient) | Q(prescription__encounter__patient__merged_into=patient),
        prescription__encounter__facility=facility, prescription__status="issued",
        prescription__issued_at__gte=timezone.now() - timedelta(days=LOOK_BACK_DAYS),
    ).exclude(pk__in=exclude_ids).select_related("prescription").prefetch_related("dispense_lines__item", "dispense_lines__dispense")
    result = []
    for row in rows:
        dispensed = list(row.dispense_lines.all())
        starts = [row.prescription.issued_at, *(line.created_at for line in dispensed)]
        if timezone.localdate(max(starts)) + timedelta(days=row.duration_days) < today:
            continue
        names = [row.drug_name, *(n for line in dispensed for n in (line.item.name, line.item.generic_name))]
        result.append(_Medicine(row.drug_name, names, row.pk, groups))
    return result


def _dose_problems(rule, plan, age, weight):
    """Yield (code, message). Anything that cannot be worked out is a problem, not a pass."""
    who = f"patients under {rule.under_age_years}"
    if age is None:
        yield "age", f"The patient's age is unknown and {rule.substance} has a limit for {who}."
        return
    dose = plan["dose_amount"]
    if dose is None:
        yield "missing", f"{rule.substance} has a limit for {who}. Enter the size of one dose in {rule.unit}."
        return
    if rule.per_kg and not weight:
        yield "weight", f"The limit for {rule.substance} is per kg and this visit has no recorded weight."
        return
    factor = weight if rule.per_kg else Decimal("1")
    basis = f" for {weight} kg" if rule.per_kg else ""
    if rule.max_single_dose is not None and dose > rule.max_single_dose * factor:
        yield "single", f"One dose of {dose.normalize():f} {rule.unit} is above the limit of {(rule.max_single_dose * factor).normalize():f} {rule.unit}{basis}."
    if rule.max_daily_dose is not None:
        frequency = plan["rx_item"].frequency
        times = DOSES_PER_DAY.get(frequency)
        limit = rule.max_daily_dose * factor
        if times is None:
            yield "daily", f"The daily limit is {limit.normalize():f} {rule.unit}{basis}, and '{plan['rx_item'].get_frequency_display()}' has no fixed number of doses."
        elif dose * times > limit:
            yield "daily", f"{(dose * times).normalize():f} {rule.unit} a day is above the limit of {limit.normalize():f} {rule.unit}{basis}."


def evaluate(*, facility, prescription, patient, plans) -> dict:
    """plans: [{"rx_item", "item", "dose_amount"}]. Returns the alerts that need a reason,
    and the state of each check."""
    groups = list(SubstanceGroup.objects.filter(facility=facility, retired_at__isnull=True))
    allergies = active_allergies(patient)
    alerts = []

    def alert(kind, key, line_id, title, message):
        alerts.append({"key": f"{kind}:{key}", "kind": kind, "prescription_item_id": line_id, "title": title, "message": message})

    medicines = []
    for plan in plans:
        medicine = _Medicine(plan["item"].name, [plan["rx_item"].drug_name, plan["item"].name, plan["item"].generic_name],
                             plan["rx_item"].pk, groups)
        medicines.append(medicine)
        for row in allergies:
            if not row.none_known and named_in(row.substance, medicine.text):
                alert("allergy", f"{medicine.line_id}:{row.pk}", medicine.line_id, f"Allergy: {row.substance}",
                      f"{medicine.label}: the patient has a recorded allergy to {row.substance} "
                      f"({row.get_severity_display().lower()} severity{', ' + row.reaction if row.reaction else ''}).")

    others = _other_medicines(facility, patient, [m.line_id for m in medicines], groups)
    seen = set()
    for rule in InteractionRule.objects.filter(facility=facility, retired_at__isnull=True):
        for medicine in medicines:
            for other in [*medicines, *others]:
                pair = (rule.pk, *sorted((medicine.line_id, other.line_id)))
                if other.line_id == medicine.line_id or pair in seen:
                    continue
                if (named_in(rule.substance_a, medicine.text) and named_in(rule.substance_b, other.text)) or (
                        named_in(rule.substance_b, medicine.text) and named_in(rule.substance_a, other.text)):
                    seen.add(pair)
                    alert("interaction", ":".join(map(str, pair)), medicine.line_id,
                          f"Interaction: {rule.substance_a} and {rule.substance_b}",
                          f"{medicine.label} with {other.label}: {rule.message} (Source: {rule.source})")

    checks = {"allergies": allergy_status(allergies), **rule_status(facility)}
    age = age_in_years(patient)
    rules = list(PaediatricDoseRule.objects.filter(facility=facility, retired_at__isnull=True))
    weight = None
    if any(rule.per_kg for rule in rules):
        vitals = latest_vitals(prescription.encounter_id)
        weight = vitals.weight_kg if vitals else None
    uncovered = []
    for plan, medicine in zip(plans, medicines):
        named = [rule for rule in rules if named_in(rule.substance, medicine.text)]
        for rule in named:
            if age is None or age < rule.under_age_years:
                for code, message in _dose_problems(rule, plan, age, weight):
                    alert("dose", f"{medicine.line_id}:{rule.pk}:{code}", medicine.line_id,
                          f"Children's dose: {rule.substance}", f"{medicine.label}: {message} (Source: {rule.source})")
        if not named:
            uncovered.append(medicine.label)
    if rules and uncovered and (age is None or age < max(rule.under_age_years for rule in rules)):
        checks["paediatric_dose"] = {
            "status": "partial",
            "message": f"No children's dose limit is set up for {', '.join(uncovered)}. Those doses were NOT checked.",
        }
    return {"alerts": alerts, "checks": checks}
