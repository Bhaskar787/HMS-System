"""Selectors, module switch-off blockers, and patient merge dependency checks."""
from .models import AiSuggestion, DowntimeBackEntry


def module_blocker(facility, module_code: str) -> str:
    """Return a user-facing blocker reason if disabling the module would orphan active review work."""
    if module_code == "edge":
        pending = DowntimeBackEntry.objects.filter(
            facility=facility, status=DowntimeBackEntry.Status.PENDING_REVIEW
        ).count()
        if pending:
            return f"Edge sync cannot be disabled while {pending} downtime back-entries are pending review."
    elif module_code == "ai_pilots":
        pending = AiSuggestion.objects.filter(
            facility=facility, status=AiSuggestion.Status.PENDING_REVIEW
        ).count()
        if pending:
            return f"AI pilots cannot be disabled while {pending} suggestions are pending review."
    return ""


def merge_rows(patient_ids) -> dict:
    """Lock and return unresolved platform_ops records tied to patients being merged."""
    return {
        "pending_downtime_entries": list(
            DowntimeBackEntry.objects.select_for_update(nowait=True)
            .filter(patient_id__in=patient_ids, status=DowntimeBackEntry.Status.PENDING_REVIEW)
            .order_by("pk")
            .values("id", "entry_kind", "updated_at")
        ),
        "pending_ai_suggestions": list(
            AiSuggestion.objects.select_for_update(nowait=True)
            .filter(patient_id__in=patient_ids, status=AiSuggestion.Status.PENDING_REVIEW)
            .order_by("pk")
            .values("id", "pilot_type", "updated_at")
        ),
    }


def merge_blockers(rows) -> list[str]:
    blockers = []
    if rows.get("pending_downtime_entries"):
        blockers.append("Pending downtime back-entries exist for this patient. Review them first.")
    if rows.get("pending_ai_suggestions"):
        blockers.append("Unreviewed AI draft suggestions exist for this patient. Review them first.")
    return blockers
