from django.db.models import Q

from apps.core.models import Department, Facility
from apps.core.modules import is_module_enabled

from .models import RolePermission, StaffProfile
from .selectors import active_role_assignments, staff_profile_for


def facility_for_request(request) -> Facility | None:
    """Resolve a facility only when the user is assigned to its scope."""
    if not getattr(request.user, "is_authenticated", False):
        return None
    code = request.headers.get("X-Facility-Code") or request.GET.get("facility")
    facilities = Facility.objects.filter(is_active=True)
    if getattr(request.user, "is_superuser", False):
        if code:
            return facilities.filter(code=code).first()
        return facilities.order_by("code").first()

    staff = staff_profile_for(request.user)
    staff_is_active = (
        staff is not None
        and staff.status == StaffProfile.Status.ACTIVE
        and staff.facility.is_active
    )
    assignments = active_role_assignments(request.user)
    if code:
        # Role assignments are date-filtered through the selector; use its facility ids.
        allowed_ids = assignments.values_list("facility_id", flat=True)
        if staff_is_active:
            allowed_ids = list(allowed_ids) + [staff.facility_id]
        return facilities.filter(code=code, pk__in=allowed_ids).first()
    if staff_is_active:
        return staff.facility
    assignment = assignments.select_related("facility").first()
    return assignment.facility if assignment else None


def department_scope_is_valid(request) -> bool:
    """An unknown or cross-facility department must not become a wider scope."""
    code = request.headers.get("X-Department-Code") or request.GET.get("department")
    return not code or department_for_request(request) is not None


def department_for_request(request) -> Department | None:
    code = request.headers.get("X-Department-Code") or request.GET.get("department")
    facility = facility_for_request(request)
    if facility is None:
        return None
    if code:
        # An invalid or cross-facility department must not silently widen the
        # request to every department assignment.
        return Department.objects.filter(facility=facility, code=code, is_active=True).first()
    staff = staff_profile_for(request.user)
    if staff is not None and staff.facility_id == facility.id and staff.department_id:
        return staff.department if staff.department.is_active else None
    return None


def _scoped_assignments(user, facility: Facility | None, department: Department | None):
    qs = active_role_assignments(user)
    if facility is not None:
        qs = qs.filter(facility=facility)
    if department is not None:
        qs = qs.filter(Q(department__isnull=True) | Q(department=department))
    else:
        # Without a resolved department, only facility-wide roles apply.
        # Department-specific grants must never be unioned across departments.
        qs = qs.filter(department__isnull=True)
    return qs


def granted_permission_codes(user, *, facility=None, department=None, explicit_only=False) -> set[str]:
    """Permissions from today's role assignments, ignoring module switches."""
    if not getattr(user, "is_authenticated", False):
        return set()
    if not getattr(user, "is_active", False):
        return set()
    if getattr(user, "is_superuser", False) and not explicit_only:
        staff = staff_profile_for(user)
        if staff is not None and (
            staff.status != StaffProfile.Status.ACTIVE or not staff.facility.is_active
        ):
            return set()
        from .rbac_catalog import all_permission_codes, permission_code

        return {permission_code(module, action) for module, action in all_permission_codes()}
    group_ids = list(_scoped_assignments(user, facility, department).values_list("group_id", flat=True))
    if not group_ids:
        return set()
    from .rbac_catalog import all_permission_codes, permission_code
    catalog = {permission_code(module, action) for module, action in all_permission_codes()}
    return set(
        RolePermission.objects.filter(group_id__in=group_ids).values_list("permission__code", flat=True)
    ) & catalog


def effective_permission_codes(user, *, facility=None, department=None) -> set[str]:
    """Granted permissions whose module is currently enabled at the facility."""
    granted = granted_permission_codes(user, facility=facility, department=department)
    if not granted:
        return set()
    enabled = set()
    for code in granted:
        module_code = code.split(".", 1)[0]
        if is_module_enabled(facility, module_code):
            enabled.add(code)
    return enabled


def user_has_permission(user, permission_code: str, *, facility=None, department=None) -> bool:
    return permission_code in effective_permission_codes(
        user, facility=facility, department=department
    )
