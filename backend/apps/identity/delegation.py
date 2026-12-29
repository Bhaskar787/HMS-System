"""Scope and delegation rules for HMS administration APIs."""
from dataclasses import dataclass

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from .access import (
    department_for_request, department_scope_is_valid, facility_for_request,
    user_has_permission, user_has_scoped_permission,
)
from .models import RoleAssignment, RolePermission
from .rbac_catalog import ROLES, permissions_for_role

PRIVILEGED_ROLES = {"Hospital administrator", "IT administrator"}


def is_system_admin(user):
    return bool(user.is_authenticated and user.is_active and user.is_superuser)


@dataclass(frozen=True)
class ManagementScope:
    facility: object
    department: object = None

    def contains_department(self, department):
        return self.department is None or (
            department is not None and department.pk == self.department.pk
        )


def management_scope(request, permission="admin.write"):
    """Resolve the actual grant, independently of the selected department."""
    facility = facility_for_request(request)
    if facility is None or not department_scope_is_valid(request):
        raise PermissionDenied("Select an authorized facility and department.")
    explicit = bool(request.headers.get("X-Department-Code") or request.GET.get("department"))
    if explicit:
        department = department_for_request(request)
        if department and user_has_scoped_permission(request.user, permission, facility=facility, department=department):
            return ManagementScope(facility, department)
        raise PermissionDenied("No administrative grant for this department.")
    if user_has_scoped_permission(request.user, permission, facility=facility):
        return ManagementScope(facility)
    department = department_for_request(request)
    if department and user_has_scoped_permission(
        request.user, permission, facility=facility, department=department
    ):
        return ManagementScope(facility, department)
    raise PermissionDenied("No administrative grant for this scope.")


def role_is_delegatable(name):
    """Customized roles with administrative or additional grants require a system admin."""
    if name not in ROLES or name in PRIVILEGED_ROLES:
        return False
    grants = set(RolePermission.objects.filter(group__name=name)
                 .values_list("permission__code", flat=True))
    protected_grants = {"laboratory.catalog_configure", "laboratory.catalog_approve"}
    return (not grants.intersection(protected_grants)
            and not any(code.startswith("admin.") for code in grants)
            and grants <= permissions_for_role(name))


def require_delegation(request, scope, role, department):
    if not scope.contains_department(department):
        raise PermissionDenied("Cannot delegate outside your department.")
    if not is_system_admin(request.user) and not role_is_delegatable(role):
        raise PermissionDenied("This role requires system administrator authorization.")


def require_staff_management(request, scope, staff):
    if staff.facility_id != scope.facility.pk:
        raise PermissionDenied("Staff member is outside your authorized scope.")
    assignments = RoleAssignment.objects.filter(
        user_id=staff.user_id, facility=scope.facility, revoked_at__isnull=True,
    ).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=timezone.localdate()))
    if scope.department and not (
        assignments.filter(department=scope.department).exists()
        or (not assignments.exists() and staff.department_id == scope.department.pk)
    ):
        raise PermissionDenied("Staff member is outside your authorized scope.")
    if is_system_admin(request.user):
        return
    if staff.user_id == request.user.pk or (staff.user_id and (
        staff.user.is_superuser or staff.user.user_permissions.exists()
        or staff.user.groups.filter(permissions__isnull=False).exists()
    )):
        raise PermissionDenied("This account requires system administrator authorization.")
    # Include future assignments so a scheduled privileged grant cannot be bypassed.
    if scope.department and assignments.exclude(department=scope.department).exists():
        raise PermissionDenied("Account has authority outside your department.")
    if any(not role_is_delegatable(name) for name in assignments.values_list("group__name", flat=True).distinct()):
        raise PermissionDenied("This account requires system administrator authorization.")
