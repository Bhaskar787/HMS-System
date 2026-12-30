"""Read-only questions other modules may ask EMR (ADR-001: they call these,
never the EMR tables)."""

from django.db.models import Prefetch, Q

from apps.patients.selectors import visible_patient_queryset

from .models import ClinicalNote, Diagnosis, DiagnosisCode, Encounter, Prescription, Vitals

def visible_encounters(facility):
    """Encounters of this facility whose patient the caller may see
    (restricted and merged patients stay hidden, as in patient search)."""
    return Encounter.objects.filter(
        facility=facility, patient__in=visible_patient_queryset(facility)
    ).select_related("department", "practitioner__staff", "patient")


def encounter_for_appointment(appointment_id):
    return Encounter.objects.filter(appointment_id=appointment_id).first()


def encounter_for_walk_in_ticket(ticket_id):
    return Encounter.objects.filter(walk_in_ticket_id=ticket_id).first()


def encounter_summary(encounter_id):
    """Small header for other modules (billing's invoice header, pharmacy):
    no clinical content. None when not found."""
    row = (
        Encounter.objects.filter(pk=encounter_id)
        .values("id", "number", "encounter_type", "status", "facility_id", "department_id",
                "patient_id", "practitioner_id", "opened_at", "closed_at")
        .first()
    )
    return row



def vitals_for_encounter(encounter_id):
    """Every set for one visit, newest first, with who recorded it. Sets that were
    later corrected are still returned (history is kept) and marked by `corrections`."""
    return (
        Vitals.objects.filter(encounter_id=encounter_id)
        .select_related("created_by__staff_profile")
        .prefetch_related("corrections")
    )


def latest_vitals(encounter_id):
    """The newest set that has not been replaced by a correction, or None."""
    return vitals_for_encounter(encounter_id).filter(corrections__isnull=True).first()


def note_for_encounter(encounter_id):
    """The visit's note with its addenda and authors, or None."""
    return (
        ClinicalNote.objects.filter(encounter_id=encounter_id)
        .select_related("author__staff", "signed_by__staff_profile")
        .prefetch_related("addenda__author__staff")
        .first()
    )


def note_status(encounter_id) -> str:
    """"none", "draft" or "signed": lets the screen warn before Complete."""
    status = ClinicalNote.objects.filter(encounter_id=encounter_id).values_list("status", flat=True).first()
    return status or "none"


def prescriptions_for_encounter(encounter_id):
    """Every prescription of the visit (cancelled ones included, marked), newest first."""
    return (
        Prescription.objects.filter(encounter_id=encounter_id)
        .select_related("prescriber__staff")
        .prefetch_related("items")
    )


def prescription_for_dispense(prescription_id):
    """For pharmacy (ADR-001): an issued prescription with its lines and the patient,
    or None if it does not exist or was cancelled."""
    return (
        Prescription.objects.filter(pk=prescription_id, status=Prescription.Status.ISSUED)
        .select_related("encounter__patient", "prescriber__staff")
        .prefetch_related("items")
        .first()
    )


def search_diagnosis_codes(query, *, system=DiagnosisCode.System.ICD10, limit=20):
    """Codes whose code starts with, or whose title contains, the query (active only).
    "j20" finds J20.9; "bronch" finds Acute bronchitis. Codes that match by code come first."""
    query = (query or "").strip()
    if len(query) < 2:
        return []
    matches = DiagnosisCode.objects.filter(system=system, is_active=True).filter(
        Q(code__istartswith=query) | Q(title__icontains=query)
    )
    by_code = list(matches.filter(code__istartswith=query)[:limit])
    by_title = list(matches.exclude(pk__in=[c.pk for c in by_code])[: max(limit - len(by_code), 0)])
    return by_code + by_title


def diagnoses_for_encounter(encounter_id):
    """Every diagnosis of the visit (removed ones included, marked), primary first."""
    return Diagnosis.objects.filter(encounter_id=encounter_id).select_related("author__staff")


def active_diagnoses(encounter_id):
    """For billing and insurance claims later: the visit's current diagnoses with codes."""
    return diagnoses_for_encounter(encounter_id).filter(status=Diagnosis.Status.ACTIVE)


HISTORY_PAGE_MAX = 50


def patient_history(facility, patient_id, *, authorized=None, before_id=None, limit=20):
    """The patient's past visits at this facility, newest first: one row per visit with its
    chief complaint, current diagnoses, latest vitals and issued medicines.

    Cancelled visits are left out (the patient was never seen). Restricted and merged
    patients return nothing, as in patient search."""
    limit = max(1, min(limit, HISTORY_PAGE_MAX))
    visits = (
        (authorized if authorized is not None else Encounter.objects.none())
        .filter(patient_id=patient_id, facility=facility, patient__in=visible_patient_queryset(facility))
        .exclude(status=Encounter.Status.CANCELLED)
        .select_related("note")
        .prefetch_related(
            Prefetch("diagnoses", queryset=Diagnosis.objects.filter(status=Diagnosis.Status.ACTIVE),
                     to_attr="current_diagnoses"),
            Prefetch("vitals", queryset=Vitals.objects.filter(corrections__isnull=True).order_by("-taken_at", "-pk"),
                     to_attr="current_vitals"),
            Prefetch("prescriptions",
                     queryset=Prescription.objects.filter(status=Prescription.Status.ISSUED).prefetch_related("items"),
                     to_attr="issued_prescriptions"),
        )
        .order_by("-opened_at", "-pk")
    )
    if before_id is not None:
        anchor = authorized.filter(pk=before_id, patient_id=patient_id, facility=facility).values("opened_at", "pk").first()
        if anchor is None:
            return []
        visits = visits.filter(Q(opened_at__lt=anchor["opened_at"]) | Q(opened_at=anchor["opened_at"], pk__lt=anchor["pk"]))
    return list(visits[:limit])

def active_encounter_count(facility):
    """Dependency count only; never disclose clinical content to module administrators."""
    return Encounter.objects.filter(facility=facility, status__in=Encounter.ACTIVE).count()
