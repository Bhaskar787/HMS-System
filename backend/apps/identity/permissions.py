from rest_framework.permissions import BasePermission

from apps.core.audit import record_security_event
from apps.core.modules import is_module_enabled

from .access import department_for_request, department_scope_is_valid, facility_for_request, user_has_permission


def _record_denial(request, view, reason):
    user = getattr(request, "user", None)
    if not user or not user.is_authenticated:
        return
    route = getattr(getattr(request, "resolver_match", None), "url_name", "") or view.__class__.__name__
    record_security_event(
        request=request,
        actor=user,
        facility=facility_for_request(request),
        action="authorization.denied",
        result="failure",
        resource_type="api",
        resource_id=route,
        metadata={"method": request.method, "requirement": reason},
    )


def require_module(module_code: str):
    """DRF permission: the module must be enabled for the selected facility."""

    class ModuleEnabled(BasePermission):
        message = f"The {module_code} module is disabled for this facility."

        def has_permission(self, request, view):
            if not request.user or not request.user.is_authenticated or not request.user.is_active:
                _record_denial(request, view, f"module:{module_code}")
                return False
            facility = facility_for_request(request)
            allowed = is_module_enabled(facility, module_code)
            if not allowed:
                _record_denial(request, view, f"module:{module_code}")
            return allowed

    ModuleEnabled.__name__ = f"ModuleEnabled_{module_code}"
    return ModuleEnabled


def require_permission(permission_code: str):
    """DRF permission: the caller must hold this module action at the facility."""

    class HasModulePermission(BasePermission):
        message = "You do not have permission to perform this action."

        def has_permission(self, request, view):
            user = request.user
            if not user or not user.is_authenticated or not user.is_active:
                _record_denial(request, view, f"permission:{permission_code}")
                return False
            facility = facility_for_request(request)
            if not department_scope_is_valid(request):
                _record_denial(request, view, "department_scope")
                return False
            department = department_for_request(request)
            allowed = user_has_permission(
                user, permission_code, facility=facility, department=department
            )
            if not allowed:
                _record_denial(request, view, f"permission:{permission_code}")
            return allowed

    HasModulePermission.__name__ = f"Has_{permission_code.replace('.', '_')}"
    return HasModulePermission
