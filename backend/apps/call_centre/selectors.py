from datetime import timedelta

from django.db.models import Count, Min, Q
from django.utils import timezone

from apps.core.models import Department
from apps.identity.access import resolve_group_permission_codes
from apps.identity.models import RoleAssignment, StaffProfile, User
from apps.patients.models import Patient
from apps.patients.selectors import authorized_patients
from apps.scheduling.models import Slot
from apps.scheduling.selectors import available_slots, sessions_on

from .models import Enquiry


def visible_enquiries(request, facility):
    """Calls about no particular patient, and calls about patients this user may see. A merged
    record's past calls follow the record that replaced it."""
    patients = authorized_patients(request, facility).values("pk")
    return Enquiry.objects.filter(facility=facility).filter(
        Q(patient__isnull=True) | Q(patient__in=patients)
        | Q(patient__status=Patient.Status.MERGED, patient__merged_into__in=patients)
    ).select_related("patient__merged_into", "assigned_to__staff_profile", "created_by__staff_profile",
                     "appointment__slot__department", "appointment__practitioner__staff")


def filtered(rows, *, user, status="", due="", mine=False, search=""):
    today = timezone.localdate()
    if status:
        rows = rows.filter(status=status)
    if due == "overdue":
        rows = rows.filter(follow_up_on__lt=today)
    elif due == "today":
        rows = rows.filter(follow_up_on__lte=today)
    if mine:
        rows = rows.filter(assigned_to=user)
    if search:
        rows = rows.filter(Q(number__iexact=search) | Q(caller_name__icontains=search) | Q(caller_phone__contains=search))
    return rows.order_by("follow_up_on", "created_at") if status == Enquiry.Status.OPEN else rows.order_by("-created_at")


def call_takers(facility):
    """Active staff whose role here lets them work on enquiries."""
    today = timezone.localdate()
    grants = RoleAssignment.objects.filter(
        facility=facility, revoked_at__isnull=True, valid_from__lte=today,
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
    groups = [group for group in set(grants.values_list("group_id", flat=True))
              if "call_centre.write" in resolve_group_permission_codes([group], tenant_id=facility.tenant_id)]
    return User.objects.filter(
        pk__in=grants.filter(group_id__in=groups).values("user_id"), is_active=True,
        staff_profile__facility=facility, staff_profile__status=StaffProfile.Status.ACTIVE,
    ).select_related("staff_profile").order_by("staff_profile__full_name")


def module_blocker(facility) -> str:
    count = Enquiry.objects.filter(facility=facility, status=Enquiry.Status.OPEN).count()
    return f"The call centre cannot be disabled while {count} callers wait for a call back." if count else ""


def doctors_on(facility, day, department_id=None):
    """Who sits when and how full they are. Nothing about any patient."""
    departments = Department.objects.filter(facility=facility, is_active=True, is_clinical=True)
    if department_id:
        departments = departments.filter(pk=department_id)
    free = {
        (row["practitioner_id"], row["department_id"]): row
        for row in Slot.objects.filter(pk__in=available_slots().filter(facility=facility, slot_day=day).values("pk"))
        .order_by().values("practitioner_id", "department_id").annotate(count=Count("pk"), next_at=Min("start_at"))
    }
    start = timezone.make_aware(timezone.datetime.combine(day, timezone.datetime.min.time()))
    planned = {
        (row["practitioner_id"], row["department_id"]): row["count"] and row["count"] == row["blocked"]
        for row in Slot.objects.filter(facility=facility, start_at__gte=start, start_at__lt=start + timedelta(days=1))
        .order_by().values("practitioner_id", "department_id")
        .annotate(count=Count("pk"), blocked=Count("pk", filter=Q(is_blocked=True)))
    }
    rows = {}
    for department in departments.order_by("name"):
        for session in sessions_on(department.pk, day, facility_id=facility.pk):
            key = (session.practitioner_id, department.pk)
            slots = free.get(key)
            row = rows.setdefault(key, {
                "practitioner_id": session.practitioner_id, "doctor": session.practitioner.staff.full_name,
                "specialty": session.practitioner.specialty, "department_id": department.pk,
                "department": department.name, "sessions": [], "free_slots": slots["count"] if slots else 0,
                "next_free_at": slots["next_at"] if slots else None, "is_away": bool(planned.get(key, False)),
            })
            row["sessions"].append({"start": session.start_time, "end": session.end_time,
                                    "walk_in": session.is_walk_in, "room": session.room})
    return list(rows.values())
