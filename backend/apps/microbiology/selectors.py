"""Reads for culture and histopathology. The laboratory imports this module too, so it only
depends on models."""
from django.db.models import Exists, F, OuterRef, Q, Subquery

from apps.laboratory.models import LabObservationSample, LabOrder, LabOrderedTest, LabResultSet, LabTest

from .models import CultureFinding, HistologyFinding

CULTURE, HISTOPATHOLOGY = LabTest.Specialty.CULTURE, LabTest.Specialty.HISTOPATHOLOGY
AUTHORIZED = LabResultSet.State.AUTHORIZED
STAGE = CultureFinding.Stage


def finding_for(result):
    """The structured content of the result as it stands now, or None if nothing is saved yet."""
    culture = result.test_version.test.specialty == CULTURE
    rows = CultureFinding.objects.prefetch_related(
        "isolates__organism", "isolates__susceptibilities__antibiotic") if culture else (
        HistologyFinding.objects.select_related("reported_by__staff").prefetch_related("blocks"))
    return rows.filter(result_set=result, generation=result.revision).first()


def finding_data(finding):
    if finding is None:
        return None
    data = {"amendment_reason": finding.amendment_reason}
    if isinstance(finding, CultureFinding):
        return {**data, "kind": CULTURE.value, "stage": finding.stage, "growth": finding.growth,
                "comment": finding.comment, "isolates": [{
                    "organism_id": str(row.organism_id), "organism": row.organism.name, "quantity": row.quantity,
                    "susceptibilities": [{"antibiotic_id": str(item.antibiotic_id), "antibiotic": item.antibiotic.name,
                                          "result": item.result} for item in row.susceptibilities.all()],
                } for row in finding.isolates.all()]}
    return {**data, "kind": HISTOPATHOLOGY.value, "stage": STAGE.FINAL.value, "gross": finding.gross,
            "microscopy": finding.microscopy, "diagnosis": finding.diagnosis,
            "reported_by_id": finding.reported_by_id, "reported_by": finding.reported_by.staff.full_name,
            "blocks": [{"number": row.number, "slides": row.slides} for row in finding.blocks.all()]}


def specialist_snapshot(result):
    """What a report keeps for good, including names as they read on the day it was sealed."""
    data = finding_data(finding_for(result))
    if data is None:
        raise ValueError("A culture or histopathology result has no findings.")
    return {**data, "follow_up": result.follow_up}


def specialist_items():
    return LabOrderedTest.objects.exclude(test_version__test__specialty="").exclude(order__status=LabOrder.Status.CANCELLED)


def open_items():
    """Cultures and tissue still waiting for a final authorized result, corrections included."""
    latest = LabResultSet.objects.filter(ordered_test_id=OuterRef("pk")).order_by("-number")
    preliminary = CultureFinding.objects.filter(
        result_set_id=OuterRef("latest_id"), generation=F("result_set__revision"), stage=STAGE.PRELIMINARY)
    return specialist_items().annotate(
        latest_id=Subquery(latest.values("pk")[:1]), latest_state=Subquery(latest.values("state")[:1]),
        latest_invalidated=Subquery(latest.values("invalidated_by_id")[:1]),
    ).filter(Q(latest_id__isnull=True) | ~Q(latest_state=AUTHORIZED) | Q(latest_invalidated__isnull=False)
             | Exists(preliminary))


def module_blocker(facility) -> str:
    """Why the module cannot be switched off now, or an empty string."""
    count = open_items().filter(order__facility=facility).count()
    return (f"Microbiology and histopathology cannot be disabled while {count} ordered tests wait for a final result."
            if count else "")


def antibiogram(facility, *, date_from, date_to, first_isolate_only=False):
    """Count S, I and R per organism and antibiotic from final authorized cultures only."""
    from apps.patients.selectors import visible_patient_queryset

    newer = LabResultSet.objects.filter(
        ordered_test_id=OuterRef("result_set__ordered_test_id"), number__gt=OuterRef("result_set__number"),
        state=AUTHORIZED)
    # Links without an observation name the specimens the result was opened with.
    collected = LabObservationSample.objects.filter(
        result_set_id=OuterRef("result_set_id"), observation__isnull=True,
    ).order_by("assignment__specimen__collected_at").values("assignment__specimen__collected_at")
    findings = CultureFinding.objects.filter(
        facility=facility, stage=STAGE.FINAL, generation=F("result_set__revision"), result_set__state=AUTHORIZED,
        result_set__invalidated_by__isnull=True,
        result_set__ordered_test__order__patient__in=visible_patient_queryset(facility),
    ).exclude(Exists(newer)).annotate(
        collected_at=Subquery(collected[:1]), patient_id=F("result_set__ordered_test__order__patient_id"),
    ).filter(collected_at__date__gte=date_from, collected_at__date__lte=date_to).order_by(
        "collected_at", "pk").prefetch_related("isolates__organism", "isolates__susceptibilities__antibiotic")

    organisms, seen, patients = {}, set(), set()
    cultures = grown = isolates = 0
    for finding in findings:
        cultures += 1
        grown += finding.growth == CultureFinding.Growth.GROWTH
        for isolate in finding.isolates.all():
            key = (finding.patient_id, isolate.organism_id)
            if first_isolate_only and key in seen:
                continue
            seen.add(key)
            isolates += 1
            patients.add(finding.patient_id)
            row = organisms.setdefault(isolate.organism_id, {
                "organism": isolate.organism.name, "isolates": 0, "patients": set(), "antibiotics": {}})
            row["isolates"] += 1
            row["patients"].add(finding.patient_id)
            for item in isolate.susceptibilities.all():
                counts = row["antibiotics"].setdefault(item.antibiotic_id, {
                    "antibiotic": item.antibiotic.name, "tested": 0, "S": 0, "I": 0, "R": 0})
                counts["tested"] += 1
                counts[item.result] += 1
    return {
        "date_from": date_from, "date_to": date_to, "first_isolate_only": first_isolate_only,
        "final_cultures": cultures, "cultures_with_growth": grown, "isolates": isolates, "patients": len(patients),
        "denominator": (
            "Each count is out of the isolates tested against that antibiotic, not all isolates of the organism. "
            + ("Only the first isolate of each organism from each patient in the period is counted. " if first_isolate_only
               else "Every isolate is counted, so a patient cultured twice counts twice. ")
            + "Source: final authorized cultures, by specimen collection date. Preliminary, returned and invalidated "
              "results and restricted patient records are left out."),
        "organisms": sorted(({**row, "patients": len(row["patients"]),
                              "antibiotics": sorted(row["antibiotics"].values(), key=lambda item: item["antibiotic"])}
                             for row in organisms.values()), key=lambda row: row["organism"]),
    }
