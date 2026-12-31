"""Scoped, reversible administration and terminal employment departure."""
from django.conf import settings
from django.contrib.auth.hashers import check_password
from django.contrib.auth import get_user_model
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied, ValidationError

from apps.core.audit import record_security_event
from apps.core.lifecycle import (
    LifecycleConflict, LifecyclePolicy, consume_lifecycle_confirmation, issue_lifecycle_confirmation,
)
from apps.core.models import Department, Facility, FacilityModule, GROUP_CODE_PATTERN
from django.core.validators import RegexValidator
from django.core.exceptions import ValidationError as DjangoValidationError
from apps.portal.models import PatientAccount
from apps.scheduling.models import Appointment, DoctorSchedule
from .delegation import is_system_admin, management_scope, require_staff_management
from .models import PractitionerProfile, RoleAssignment, StaffProfile

REASONS = ("operational_change", "security_concern", "employment_change", "administrative_correction")
ACTIONS = {"facility": ("deactivate", "restore"), "department": ("deactivate", "restore"),
           "staff": ("suspend", "reactivate", "depart")}


def lock_active_scope(facility, department=None):
    """Call inside creation transactions before assigning new active work."""
    from apps.scheduling.services import _share_lock
    _share_lock(Facility, facility.pk)
    if not Facility.objects.filter(pk=facility.pk, is_active=True).exists():
        raise LifecycleConflict("Facility is inactive.")
    if department:
        _share_lock(Department, department.pk)
        if not Department.objects.filter(pk=department.pk, facility=facility, is_active=True).exists():
            raise LifecycleConflict("Department is inactive.")


def _ids(query):
    return list(query.order_by("pk").values_list("pk", flat=True))


def _assignments(**filters):
    today = timezone.localdate()
    return RoleAssignment.objects.filter(revoked_at__isnull=True, **filters).filter(
        Q(valid_to__isnull=True) | Q(valid_to__gte=today))


def protected_staff(row, facility, actor):
    return (not row.user_id or row.user.is_superuser or row.user_id == actor.pk
            or PatientAccount.objects.filter(user_id=row.user_id).exists()
            or _assignments(user_id=row.user_id).exclude(facility=facility).exists())


def _appointments(**filters):
    return Appointment.objects.filter(**filters).filter(
        Q(status__in=[Appointment.Status.CHECKED_IN, Appointment.Status.IN_CONSULTATION]) |
        Q(status__in=[Appointment.Status.BOOKED, Appointment.Status.HELD], slot__start_at__gte=timezone.now()))


def _snapshot(state, items, blocking):
    return {"state": state, "rows": items, "dependencies": [
        f"{label.replace('_', ' ').capitalize()}: {len(ids) if isinstance(ids, list) else ids}"
        for label, ids in items.items()
    ], "blockers": [
        f"Resolve {label.replace('_', ' ')} before continuing."
        for label in blocking if items.get(label)
    ]}


def _facility_details(row, action):
    from apps.laboratory.selectors import unresolved_orders
    from apps.queue.selectors import unresolved_ticket_states
    items = {
        "active_departments": _ids(Department.objects.filter(facility=row, is_active=True)),
        "active_staff": _ids(StaffProfile.objects.filter(facility=row, status=StaffProfile.Status.ACTIVE)),
        "role_assignments": _ids(_assignments(facility=row)),
        "practitioners": _ids(PractitionerProfile.objects.filter(staff__facility=row, staff__status=StaffProfile.Status.ACTIVE)),
        "active_schedules": _ids(DoctorSchedule.objects.filter(facility=row, is_active=True).filter(
            Q(valid_to__isnull=True) | Q(valid_to__gte=timezone.localdate()))),
        "appointments_and_holds": _ids(_appointments(slot__facility=row)),
        "unresolved_walk_in_tickets": unresolved_ticket_states(facility=row),
        "unresolved_laboratory_orders": unresolved_orders(facility=row),
        "enabled_modules": _ids(FacilityModule.objects.filter(facility=row, is_enabled=True)),
        "portal_configuration": int(settings.PORTAL_FACILITY_CODE == row.code),
        "active_portal_accounts": _ids(PatientAccount.objects.filter(patient__registered_facility=row, is_active=True)),
    }
    blocked = ("active_departments", "active_staff", "role_assignments", "practitioners",
               "active_schedules", "appointments_and_holds", "unresolved_walk_in_tickets",
               "unresolved_laboratory_orders",
               "portal_configuration", "active_portal_accounts")
    return _snapshot({"active": row.is_active}, items, blocked if action == "deactivate" else ())


def _department_details(row, action):
    from apps.laboratory.selectors import unresolved_orders
    from apps.queue.selectors import unresolved_ticket_states
    items = {
        "active_staff": _ids(StaffProfile.objects.filter(department=row, status=StaffProfile.Status.ACTIVE)),
        "practitioner_associations": _ids(PractitionerProfile.objects.filter(
            staff__department=row, staff__status=StaffProfile.Status.ACTIVE)),
        "active_schedules": _ids(DoctorSchedule.objects.filter(department=row, is_active=True).filter(
            Q(valid_to__isnull=True) | Q(valid_to__gte=timezone.localdate()))),
        "appointments_and_holds": _ids(_appointments(slot__department=row)),
        "unresolved_walk_in_tickets": unresolved_ticket_states(department=row),
        "unresolved_laboratory_orders": unresolved_orders(department=row),
        "role_assignments": _ids(_assignments(department=row)),
    }
    return _snapshot({"active": row.is_active, "facility_active": row.facility.is_active},
                     items, tuple(items) if action == "deactivate" else ())


def _staff_details(row, action):
    from apps.core.modules import is_module_enabled
    from apps.laboratory.selectors import unresolved_orders
    from apps.queue.selectors import unresolved_ticket_states
    practitioner = PractitionerProfile.objects.filter(staff=row).first()
    hr_blockers = []
    if is_module_enabled(row.facility, "hr"):
        from apps.hr.selectors import staff_departure_blockers
        hr_blockers = staff_departure_blockers(row)
    items = {
        "role_assignments": _ids(_assignments(user_id=row.user_id)) if row.user_id else [],
        "active_schedules": _ids(DoctorSchedule.objects.filter(practitioner=practitioner, is_active=True).filter(
            Q(valid_to__isnull=True) | Q(valid_to__gte=timezone.localdate()))) if practitioner else [],
        "appointments_and_holds": _ids(_appointments(practitioner=practitioner)) if practitioner else [],
        "unresolved_walk_in_tickets": unresolved_ticket_states(practitioner=practitioner) if practitioner else [],
        "unresolved_laboratory_orders": unresolved_orders(practitioner=practitioner) if practitioner else [],
        "hr_offboarding_blockers": hr_blockers,
    }
    return _snapshot({
        "status": row.status, "active": row.user.is_active, "joined": str(row.joined_on),
        "left": str(row.left_on), "facility_active": row.facility.is_active,
        "department_active": row.department.is_active if row.department_id else True,
        "registration_valid_until": str(practitioner.valid_until) if practitioner else None,
    }, items, ("appointments_and_holds", "unresolved_walk_in_tickets", "hr_offboarding_blockers") if action == "depart" else ())


def _policy(kind, action):
    if action not in ACTIONS.get(kind, ()):
        raise ValidationError("Unsupported lifecycle action.")

    def scope(request, row):
        if kind == "facility":
            if not is_system_admin(request.user):
                raise PermissionDenied("System administrator access is required.")
            return row, None
        resolved = management_scope(request)
        facility_id = row.facility_id
        if facility_id != resolved.facility.pk:
            raise PermissionDenied("Record is outside your authorized scope.")
        if kind == "department" and resolved.department is not None:
            raise PermissionDenied("Facility-wide administration is required.")
        if kind == "staff":
            require_staff_management(request, resolved, row)
            if protected_staff(row, resolved.facility, request.user):
                raise PermissionDenied("This account has protected or external associations.")
        return resolved.facility, resolved.department

    def inspect(row, facility, department):
        if kind == "facility":
            if row.is_active != (action == "deactivate"):
                raise LifecycleConflict("Facility is already in the requested state.")
            if action == "restore":
                try:
                    RegexValidator(GROUP_CODE_PATTERN)(row.group_code)
                except DjangoValidationError:
                    raise LifecycleConflict("Facility configuration requires correction.") from None
            return _facility_details(row, action)
        if kind == "department":
            if not row.facility.is_active or row.is_active != (action == "deactivate"):
                raise LifecycleConflict("Department or facility is not eligible.")
            return _department_details(row, action)
        if action == "suspend" and row.status != StaffProfile.Status.ACTIVE:
            raise LifecycleConflict("Only active staff can be suspended.")
        if action == "reactivate":
            if row.status not in (StaffProfile.Status.SUSPENDED, StaffProfile.Status.ON_LEAVE):
                raise LifecycleConflict("Only suspended staff can be reactivated.")
            if (row.left_on is not None or (row.joined_on and row.joined_on > timezone.localdate())
                    or not row.facility.is_active or (row.department_id and not row.department.is_active)):
                raise LifecycleConflict("Employment or organizational scope is not eligible.")
            roles = _assignments(user_id=row.user_id, facility=row.facility, valid_from__lte=timezone.localdate())
            roles = roles.filter(Q(department__isnull=True) | Q(department_id=row.department_id))
            if not roles.exists():
                raise LifecycleConflict("A currently valid role assignment is required.")
        if action == "depart" and row.status == StaffProfile.Status.LEFT:
            raise LifecycleConflict("Employment departure is already recorded.")
        return _staff_details(row, action)

    model = {"facility": Facility, "department": Department, "staff": StaffProfile}[kind]
    return LifecyclePolicy(model=model, permission="" if kind == "facility" else "admin.write",
        scope_resolver=scope, authorize=lambda *args: None, inspect_locked=inspect,
        audit_action=f"{kind}.lifecycle.{action}")


def _lock_context(kind, resource_id):
    """Match booking lock order before checking dependencies."""
    from apps.scheduling.services import _share_lock
    if kind == "facility":
        # Registration locks facilities before writing actor-linked audit rows.
        # Take the facility lock before the lifecycle service locks the actor.
        Facility.objects.select_for_update().filter(pk=resource_id).first()
    elif kind == "department":
        facility_id = Department.objects.filter(pk=resource_id).values_list("facility_id", flat=True).first()
        _share_lock(Facility, facility_id)
        Department.objects.select_for_update().filter(pk=resource_id).first()
    elif kind == "staff":
        profile = StaffProfile.objects.filter(pk=resource_id).values("facility_id").first()
        practitioner_id = PractitionerProfile.objects.filter(staff_id=resource_id).values_list("pk", flat=True).first()
        if practitioner_id:
            PractitionerProfile.objects.select_for_update().get(pk=practitioner_id)
        if profile:
            _share_lock(Facility, profile["facility_id"])


@transaction.atomic
def preview(request, kind, resource_id, action):
    if kind == "facility" and not is_system_admin(request.user):
        raise PermissionDenied("System administrator access is required.")
    policy = _policy(kind, action)
    _lock_context(kind, resource_id)
    return issue_lifecycle_confirmation(request, policy=policy, resource_id=resource_id)


@transaction.atomic
def apply(request, kind, resource_id, action, *, confirmation, reason, confirmed, password=""):
    if kind == "facility" and not is_system_admin(request.user):
        raise PermissionDenied("System administrator access is required.")
    if reason not in REASONS or confirmed is not True:
        raise ValidationError("An approved reason and confirmation are required.")
    policy = _policy(kind, action)
    _lock_context(kind, resource_id)
    row, facility, department = consume_lifecycle_confirmation(
        request, policy=policy, resource_id=resource_id, token=confirmation)
    details = policy.inspect_locked(row, facility, department)
    if details["blockers"]:
        raise LifecycleConflict("Dependencies must be resolved before this action.")
    if kind == "facility" or (kind == "staff" and action == "depart"):
        if not isinstance(password, str) or not check_password(password, request.user.password):
            raise PermissionDenied("Recent authentication is required.")
    if kind in ("facility", "department"):
        previous = "active" if row.is_active else "inactive"
        row.is_active = action == "restore"
        row.save(update_fields=["is_active"])
        if not row.is_active:
            from apps.patients.access_services import invalidate_access
            invalidate_access(request=request, facility=row if kind == "facility" else row.facility,
                              department=row if kind == "department" else None,
                              reason=kind + "_deactivated")
        new = "active" if row.is_active else "inactive"
    else:
        # Lock the account to serialize credential redemption and session changes.
        user = get_user_model().objects.select_for_update().get(pk=row.user_id)
        previous = row.status
        if action == "reactivate":
            row.status = StaffProfile.Status.ACTIVE
            user.is_active = True
        else:
            row.status = StaffProfile.Status.LEFT if action == "depart" else StaffProfile.Status.SUSPENDED
            user.is_active = False
            if action == "depart":
                row.left_on = timezone.localdate()
                for assignment in _assignments(user_id=user, facility=facility).select_for_update():
                    assignment.revoked_at = timezone.now()
                    assignment.revoked_by = request.user
                    assignment.save(update_fields=["revoked_at", "revoked_by"])
        user.save(update_fields=["is_active"])
        row.save(update_fields=["status", "left_on"])
        new = row.status
        department = row.department
    record_security_event(request=request, actor=request.user, facility=facility, action=policy.audit_action,
        result="success", resource_type=policy.model._meta.label_lower, resource_id=row.pk,
        metadata={"previous": previous, "new": new, "reason_code": reason,
                  "department_id": department.pk if department else None})
    return {"id": row.pk, "state": new}
