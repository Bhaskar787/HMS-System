from datetime import timedelta

from django.utils import timezone

from .models import ClinicalPrivilege, CredentialRecord, PayRun, StaffClearance


def credential_expiry_alerts(facility) -> dict:
    """90 / 60 / 30-day and already-expired credential alerts."""
    today = timezone.localdate()
    rows = (
        CredentialRecord.objects.filter(
            facility=facility,
            expiry_date__isnull=False,
            expiry_date__lte=today + timedelta(days=90),
        )
        .exclude(verification_status=CredentialRecord.VerificationStatus.REJECTED)
        .select_related("staff")
        .order_by("expiry_date")
    )
    buckets = {"expired": [], "days_30": [], "days_60": [], "days_90": []}
    for row in rows:
        item = {
            "id": str(row.pk),
            "staff_id": row.staff_id,
            "staff_code": row.staff.staff_code,
            "full_name": row.staff.full_name,
            "council": row.council,
            "registration_number": row.registration_number,
            "expiry_date": row.expiry_date.isoformat(),
            "verification_status": row.verification_status,
        }
        if row.expiry_date < today:
            buckets["expired"].append(item)
        elif row.expiry_date <= today + timedelta(days=30):
            buckets["days_30"].append(item)
        elif row.expiry_date <= today + timedelta(days=60):
            buckets["days_60"].append(item)
        else:
            buckets["days_90"].append(item)
    return buckets


def staff_departure_blockers(staff) -> list[str]:
    """Expose offboarding blockers for active privileges and incomplete HR clearance."""
    blockers = []
    active_privs = ClinicalPrivilege.objects.filter(
        staff=staff, facility=staff.facility, status=ClinicalPrivilege.Status.ACTIVE
    ).count()
    if active_privs:
        blockers.append(f"{active_privs} active clinical privilege(s) must be revoked before departure.")
    pending_clearance = StaffClearance.objects.filter(
        staff=staff, facility=staff.facility, status=StaffClearance.Status.IN_PROGRESS
    ).exists()
    if pending_clearance:
        blockers.append("HR offboarding clearance checklist is still in progress.")
    return blockers


def module_blocker(facility) -> str:
    open_runs = PayRun.objects.filter(
        facility=facility, status__in=(PayRun.Status.DRAFT, PayRun.Status.CALCULATED, PayRun.Status.APPROVED)
    ).count()
    open_clearances = StaffClearance.objects.filter(
        facility=facility, status=StaffClearance.Status.IN_PROGRESS
    ).count()
    if open_runs or open_clearances:
        return (
            f"HR cannot be disabled while {open_runs} payroll run(s) are unfinalised and "
            f"{open_clearances} staff clearance(s) are in progress."
        )
    return ""
