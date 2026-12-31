from datetime import timedelta

from django.utils import timezone

from apps.patients.selectors import authorized_patients

from .models import BloodComponent, BloodRequest


def visible_requests(request, facility):
    return (
        BloodRequest.objects.filter(facility=facility, patient__in=authorized_patients(request, facility))
        .select_related("patient", "department", "requested_by")
        .prefetch_related(
            "crossmatches__component",
            "issues__component",
            "issues__transfusion__reactions",
        )
    )


def expiry_alerts(facility) -> dict:
    """Group non-discarded, non-transfused units expiring within 7, 14, and 30 days (or already expired)."""
    now = timezone.now()
    active_statuses = (BloodComponent.Status.AVAILABLE, BloodComponent.Status.RESERVED, BloodComponent.Status.QUARANTINED)
    units = BloodComponent.objects.filter(
        facility=facility,
        status__in=active_statuses,
        expires_at__lte=now + timedelta(days=30),
    ).select_related("donation").order_by("expires_at")

    buckets = {"expired": [], "days_7": [], "days_14": [], "days_30": []}
    for unit in units:
        item = {
            "id": str(unit.pk),
            "component_code": unit.component_code,
            "component_type": unit.component_type,
            "abo_group": unit.abo_group,
            "rh_factor": unit.rh_factor,
            "status": unit.status,
            "expires_at": unit.expires_at.isoformat(),
        }
        if unit.expires_at <= now:
            buckets["expired"].append(item)
        elif unit.expires_at <= now + timedelta(days=7):
            buckets["days_7"].append(item)
        elif unit.expires_at <= now + timedelta(days=14):
            buckets["days_14"].append(item)
        else:
            buckets["days_30"].append(item)
    return buckets


def module_blocker(facility) -> str:
    open_req = BloodRequest.objects.filter(facility=facility, status__in=BloodRequest.OPEN_STATUSES).count()
    active_units = BloodComponent.objects.filter(
        facility=facility, status__in=(BloodComponent.Status.RESERVED, BloodComponent.Status.ISSUED)
    ).count()
    if open_req or active_units:
        return (
            f"Blood bank cannot be disabled while {open_req} requests are open and "
            f"{active_units} units are reserved or awaiting transfusion."
        )
    return ""


def merge_rows(patient_ids) -> dict:
    requests_qs = BloodRequest.objects.filter(patient_id__in=patient_ids)
    reserved_units = BloodComponent.objects.filter(
        crossmatches__blood_request__patient_id__in=patient_ids,
        crossmatches__is_active=True,
        status__in=(BloodComponent.Status.RESERVED, BloodComponent.Status.ISSUED),
    )
    return {
        "blood_requests": list(
            requests_qs.select_for_update(nowait=True, of=("self",)).order_by("pk").values("id", "status", "updated_at")
        ),
        "reserved_blood_units": list(
            reserved_units.select_for_update(nowait=True, of=("self",)).order_by("pk").values("id", "status")
        ),
    }


def merge_blockers(rows) -> list[str]:
    blockers = []
    if any(r["status"] in BloodRequest.OPEN_STATUSES for r in rows.get("blood_requests", [])):
        blockers.append("Open blood requests exist. Issue or cancel them first.")
    if rows.get("reserved_blood_units"):
        blockers.append("Reserved or issued blood units are awaiting release or transfusion.")
    return blockers
