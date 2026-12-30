"""Scoped schedule and manual slot lifecycle operations."""
from datetime import date, timedelta
from zoneinfo import ZoneInfo

from django.db import transaction
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import record_security_event
from apps.core.lifecycle import (
    LifecycleConflict, LifecyclePolicy, consume_lifecycle_confirmation, issue_lifecycle_confirmation,
)
from apps.core.models import Department, Facility
from apps.identity.access import department_for_request, department_scope_is_valid, facility_for_request, user_has_permission
from apps.identity.models import PractitionerProfile, RoleAssignment, StaffProfile
from apps.identity.selectors import active_role_assignments, staff_profile_for
from apps.core.modules import is_module_enabled
from . import services
from .models import Appointment, DoctorSchedule, Slot

REASONS = ("operational_change", "security_concern", "administrative_correction", "availability_change")
ACTIONS = {"schedule": ("deactivate", "restore"), "slot": ("block", "unblock")}
NEPAL = ZoneInfo("Asia/Kathmandu")


def _today():
    return timezone.localtime(timezone.now(), NEPAL).date()


def _authorize(request, row, facility, department):
    if isinstance(row, Slot) and (row.facility_id, row.department_id, row.practitioner_id) != (
        row.schedule.facility_id, row.schedule.department_id, row.schedule.practitioner_id
    ):
        raise PermissionDenied("Slot scope is inconsistent.")
    selected = facility_for_request(request)
    if not selected or selected.pk != facility.pk or not department_scope_is_valid(request):
        raise PermissionDenied("Select an authorized facility.")
    if not facility.is_active or not department.is_active or department.facility_id != facility.pk:
        raise PermissionDenied("An active facility and department are required.")
    selected_department = department_for_request(request)
    explicit_department = bool(request.headers.get("X-Department-Code") or request.GET.get("department"))
    if explicit_department and selected_department and selected_department.pk != department.pk:
        raise PermissionDenied("Record is outside the selected department.")
    actor_staff = staff_profile_for(request.user)
    if (not actor_staff or actor_staff.status != StaffProfile.Status.ACTIVE
        or actor_staff.facility_id != facility.pk or not is_module_enabled(facility, "appointments")):
        raise PermissionDenied("Active staff and the appointments module are required.")
    grants = active_role_assignments(request.user).filter(facility=facility).filter(
        Q(department__isnull=True) | Q(department=department))
    def has_grant(code):
        return grants.filter(group__module_permissions__permission__code=code).exists()
    # A facility-wide grant is checked independently of the actor's home department.
    if has_grant("appointments.manage_schedule_lifecycle"):
        return
    if has_grant("appointments.manage_own_schedule_lifecycle"):
        staff = actor_staff
        if staff and row.practitioner.staff_id == staff.pk and _doctor_role(staff, facility, department):
            return
    raise PermissionDenied("No lifecycle authority for this practitioner and department.")


def allowed_actions(request, row, kind):
    """Return actions for presentation; mutation always reauthorizes."""
    if request is None:
        return []
    try:
        _authorize(request, row, row.facility, row.department)
    except PermissionDenied:
        return []
    if kind == "schedule":
        return ["deactivate" if row.is_active else "restore"]
    return ["unblock" if row.is_blocked else "block"] if row.start_at > timezone.now() else []


def authorize_schedule_read(request, row):
    facility = facility_for_request(request)
    if not facility or facility.pk != row.facility_id or not department_scope_is_valid(request):
        raise PermissionDenied("Select an authorized facility.")
    selected = department_for_request(request)
    if (request.headers.get("X-Department-Code") or request.GET.get("department")) and selected and selected.pk != row.department_id:
        raise PermissionDenied("Record is outside the selected department.")
    if user_has_permission(request.user, "admin.write", facility=facility, department=row.department):
        return
    staff = staff_profile_for(request.user)
    if (staff and staff.pk == row.practitioner.staff_id and staff.status == StaffProfile.Status.ACTIVE
        and _doctor_role(staff, facility, row.department)
        and user_has_permission(request.user, "appointments.read", facility=facility, department=row.department)):
        return
    _authorize(request, row, facility, row.department)


def _doctor_role(staff, facility, department):
    today = _today()
    return bool(staff.user_id and RoleAssignment.objects.filter(
        user_id=staff.user_id, user__is_active=True, facility=facility, group__name="Doctor",
        revoked_at__isnull=True, valid_from__lte=today,
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today)).filter(
        Q(department__isnull=True) | Q(department=department)).exists())


def _eligible(schedule):
    staff = schedule.practitioner.staff
    return (schedule.facility.is_active and schedule.department.is_active
        and schedule.department.facility_id == schedule.facility_id
        and staff.facility_id == schedule.facility_id
        and staff.status == StaffProfile.Status.ACTIVE and staff.user_id
        and staff.user.is_active and _doctor_role(staff, schedule.facility, schedule.department)
        and (not schedule.practitioner.valid_until or schedule.practitioner.valid_until >= _today()))


def _occupancy(slots):
    return Appointment.objects.filter(slot__in=slots, status__in=Appointment.ACTIVE)


def _inspect(row, facility, department, kind, action):
    from apps.queue.selectors import unresolved_tickets
    schedule = row if kind == "schedule" else row.schedule
    blockers = []
    slots = Slot.objects.filter(schedule=schedule) if kind == "schedule" else Slot.objects.filter(pk=row.pk)
    appointments = _occupancy(slots)
    occupied = list(appointments.order_by("pk").values_list("pk", "status", "hold_expires_at"))
    tickets = list(unresolved_tickets(schedule=schedule).order_by("pk").values_list("pk", "status")) if kind == "schedule" else []
    slot_rows = list(slots.order_by("pk").values_list("pk", "is_blocked", "start_at", "end_at"))
    state = {
        "schedule_id": schedule.pk, "facility_id": facility.pk, "department_id": department.pk,
        "practitioner_id": schedule.practitioner_id,
        "active": schedule.is_active, "blocked": row.is_blocked if kind == "slot" else None,
        "eligible": bool(_eligible(schedule)), "valid_from": str(schedule.valid_from),
        "valid_to": str(schedule.valid_to), "weekday": schedule.weekday,
        "start": str(schedule.start_time), "end": str(schedule.end_time), "minutes": schedule.slot_minutes,
        "slots": [(pk, blocked, str(start), str(end)) for pk, blocked, start, end in slot_rows],
        "occupancy": [(pk, status, str(expiry)) for pk, status, expiry in occupied],
        "walk_in_tickets": tickets,
    }
    if occupied:
        blockers.append("Resolve active appointments and process expired holds through the expiry workflow first.")
    if tickets and action == "deactivate":
        blockers.append("Resolve outstanding walk-in tickets before deactivating the schedule.")
    if kind == "schedule":
        if schedule.is_active != (action == "deactivate"):
            raise LifecycleConflict("Schedule is already in the requested state.")
        if action == "restore":
            if not _eligible(schedule) or (schedule.valid_to and schedule.valid_to < _today()):
                blockers.append("Facility, department, practitioner or schedule validity is not eligible.")
            try:
                services.validate_no_overlapping_schedules(schedule, schedule.valid_from, schedule.valid_to or date.max)
            except DjangoValidationError:
                blockers.append("Resolve overlapping active schedules first.")
            for _, _, start, end in slot_rows:
                if start > timezone.now() and not services.slot_matches_schedule(
                    Slot(schedule=schedule, start_at=start, end_at=end)
                ):
                    blockers.append("Resolve slots that no longer match this schedule first.")
                    break
                if start > timezone.now() and Slot.objects.filter(practitioner_id=schedule.practitioner_id,
                        start_at__lt=end, end_at__gt=start).exclude(schedule=schedule).exists():
                    blockers.append("Resolve conflicting generated slots first.")
                    break
    else:
        if row.is_blocked != (action == "unblock"):
            raise LifecycleConflict("Slot is already in the requested state.")
        if row.start_at <= timezone.now():
            blockers.append("Only future slots can be changed.")
        if not schedule.is_active or not _eligible(schedule):
            blockers.append("An active eligible schedule and practitioner are required.")
        if not blockers and not services.slot_matches_schedule(row):
            blockers.append("The slot no longer matches its schedule.")
    return {"state": state, "dependencies": [
        f"Generated slots: {len(slot_rows)}", f"Unresolved appointments and holds: {len(occupied)}",
        f"Unresolved walk-in tickets: {len(tickets)}",
        f"Manually blocked slots: {sum(bool(s[1]) for s in slot_rows)}",
    ], "blockers": blockers}


def _policy(kind, action):
    if action not in ACTIONS.get(kind, ()):
        raise ValidationError("Unsupported lifecycle action.")
    return LifecyclePolicy(
        model=DoctorSchedule if kind == "schedule" else Slot, permission="",
        scope_resolver=lambda request, row: (row.facility, row.department),
        authorize=lambda request, row, facility, department: _authorize(request, row, facility, department),
        inspect_locked=lambda row, facility, department: _inspect(row, facility, department, kind, action),
        audit_action=("clinical.schedule." if kind == "schedule" else "scheduling.slot.") +
            {"deactivate": "deactivated", "restore": "restored", "block": "blocked", "unblock": "unblocked"}[action])


def _lock(kind, resource_id):
    model = DoctorSchedule if kind == "schedule" else Slot
    practitioner_id = model.objects.filter(pk=resource_id).values_list("practitioner_id", flat=True).first()
    if practitioner_id is None:
        raise LifecycleConflict()
    services._lock_practitioner(practitioner_id)
    row = model.objects.select_for_update().get(pk=resource_id)
    schedule = row if kind == "schedule" else row.schedule
    services._share_lock(Facility, schedule.facility_id)
    services._share_lock(Department, schedule.department_id)
    services._share_lock(StaffProfile, schedule.practitioner.staff_id)
    staff = schedule.practitioner.staff
    from django.contrib.auth import get_user_model
    services._share_lock(get_user_model(), staff.user_id)
    list(RoleAssignment.objects.select_for_update().filter(user_id=staff.user_id,
        facility_id=schedule.facility_id, group__name="Doctor").order_by("pk"))
    return row


def _preauthorize(request, kind, resource_id):
    model = DoctorSchedule if kind == "schedule" else Slot
    row = model.objects.select_related("facility", "department", "practitioner__staff").filter(pk=resource_id).first()
    if row is None:
        raise PermissionDenied("Record is unavailable.")
    _authorize(request, row, row.facility, row.department)


@transaction.atomic
def preview(request, kind, resource_id, action):
    policy = _policy(kind, action)
    _preauthorize(request, kind, resource_id)
    row = _lock(kind, resource_id)
    result = issue_lifecycle_confirmation(request, policy=policy, resource_id=resource_id)
    schedule = row if kind == "schedule" else row.schedule
    result.update({"resource_id": row.pk, "practitioner": schedule.practitioner.staff.full_name,
        "department": schedule.department.name, "current_state": (
            "active" if row.is_active else "inactive") if kind == "schedule" else (
            "blocked" if row.is_blocked else "unblocked"), "proposed_state": {
                "deactivate": "inactive", "restore": "active", "block": "blocked", "unblock": "unblocked"
            }[action]})
    return result


@transaction.atomic
def apply(request, kind, resource_id, action, *, confirmation, reason, confirmed):
    if reason not in REASONS or confirmed is not True:
        raise ValidationError("An approved reason and confirmation are required.")
    policy = _policy(kind, action)
    _preauthorize(request, kind, resource_id)
    _lock(kind, resource_id)
    row, facility, department = consume_lifecycle_confirmation(
        request, policy=policy, resource_id=resource_id, token=confirmation)
    details = policy.inspect_locked(row, facility, department)
    if details["blockers"]:
        raise LifecycleConflict("Resolve dependencies before continuing.")
    if kind == "schedule":
        previous = "active" if row.is_active else "inactive"
        row.is_active = action == "restore"
        row.save(update_fields=["is_active", "updated_at"])
        new = "active" if row.is_active else "inactive"
        if row.is_active:
            start = max(_today(), row.valid_from)
            end = min(_today() + timedelta(days=30), row.valid_to or _today() + timedelta(days=30))
            if start <= end:
                try:
                    services.generate_slots(start, end, facility_id=facility.pk, schedule_id=row.pk, future_only=True)
                except DjangoValidationError as exc:
                    raise LifecycleConflict("Generated slots conflict with the schedule.") from exc
    else:
        previous = "blocked" if row.is_blocked else "unblocked"
        row.is_blocked = action == "block"
        row.save(update_fields=["is_blocked", "updated_at"])
        new = "blocked" if row.is_blocked else "unblocked"
    record_security_event(request=request, actor=request.user, facility=facility,
        action=policy.audit_action, result="success", resource_type=policy.model._meta.label_lower,
        resource_id=row.pk, metadata={"previous": previous, "new": new, "reason_code": reason,
                                     "department_id": department.pk})
    return {"id": row.pk, "state": new}
