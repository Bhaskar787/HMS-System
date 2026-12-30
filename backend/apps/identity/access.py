from django.db.models import Q

from apps.core.models import Department, Facility
from apps.core.modules import is_module_enabled
from apps.core.tenants import active_tenant_from_context

from .models import (
    RolePermission,
    StaffProfile,
    TenantRolePermission,
    TenantRolePermissionCustomization,
)
from .selectors import active_role_assignments, staff_profile_for


def facility_for_request(request) -> Facility | None:
    """Resolve a facility only when the user is assigned to its scope."""
    if not getattr(request.user, "is_authenticated", False):
        return None
    code = request.headers.get("X-Facility-Code") or request.GET.get("facility")
    facilities = Facility.objects.filter(is_active=True)
    tenant = getattr(request, "tenant", None) or active_tenant_from_context()
    if tenant is not None:
        facilities = facilities.filter(tenant=tenant)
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
    if not code:
        return True
    department = department_for_request(request)
    if not department:
        return False
    return active_role_assignments(request.user).filter(facility=department.facility).filter(
        Q(department__isnull=True) | Q(department=department)
    ).exists()


def department_for_request(request) -> Department | None:
    code = request.headers.get("X-Department-Code") or request.GET.get("department")
    facility = facility_for_request(request)
    if facility is None:
        return None
    if code:
        # An invalid or cross-facility department must not silently widen the
        # request to every department assignment.
        return Department.objects.filter(facility=facility, code=code, is_active=True).first()
    # Infer only an unambiguous assigned scope, never the profile's home.
    assignments = active_role_assignments(request.user).filter(facility=facility)
    if assignments.filter(department__isnull=True).exists():
        return None
    ids = list(assignments.exclude(department__isnull=True).values_list("department_id", flat=True).distinct()[:2])
    if len(ids) == 1:
        return Department.objects.filter(pk=ids[0], facility=facility, is_active=True).first()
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


def resolve_group_permission_codes(group_ids: list[int], tenant_id=None) -> set[str]:
    """Return granted codes for groups, applying per-tenant overrides when customized."""
    if not group_ids:
        return set()
    from .rbac_catalog import all_permission_codes, permission_code

    catalog = {permission_code(module, action) for module, action in all_permission_codes()}
    customized_group_ids: set[int] = set()
    codes: set[str] = set()
    if tenant_id is not None:
        customized_group_ids = set(
            TenantRolePermissionCustomization.objects.filter(
                tenant_id=tenant_id, group_id__in=group_ids
            ).values_list("group_id", flat=True)
        )
        if customized_group_ids:
            codes.update(
                TenantRolePermission.objects.filter(
                    tenant_id=tenant_id, group_id__in=customized_group_ids
                ).values_list("permission__code", flat=True)
            )
    baseline_ids = [gid for gid in group_ids if gid not in customized_group_ids]
    if baseline_ids:
        codes.update(
            RolePermission.objects.filter(group_id__in=baseline_ids).values_list(
                "permission__code", flat=True
            )
        )
    return codes & catalog


def granted_permission_codes(user, *, facility=None, department=None, explicit_only=False) -> set[str]:
    """Permissions from today's role assignments, ignoring module switches."""
    if not getattr(user, "is_authenticated", False):
        return set()
    if not getattr(user, "is_active", False):
        return set()
    # Global system administration remains available without an operational
    # assignment. Clinical and facility operations always require explicit grants.
    system_codes = {"admin.read", "admin.write"} if getattr(user, "is_superuser", False) and not explicit_only else set()
    if facility is None:
        return system_codes
    group_ids = list(_scoped_assignments(user, facility, department).values_list("group_id", flat=True))
    if not group_ids:
        return system_codes
    return system_codes | resolve_group_permission_codes(group_ids, tenant_id=facility.tenant_id)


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


def user_has_scoped_permission(user, permission_code, *, facility, department=None):
    """Operational authority must come from an assignment at this exact scope."""
    return bool(facility and is_module_enabled(facility, permission_code.split(".", 1)[0])
        and permission_code in granted_permission_codes(
            user, facility=facility, department=department, explicit_only=True))
