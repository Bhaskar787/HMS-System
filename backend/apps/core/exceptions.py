from rest_framework.exceptions import PermissionDenied
from rest_framework.views import exception_handler as drf_exception_handler

from .errors import ModuleDisabledError, ModuleLockedError


def exception_handler(exc, context):
    if isinstance(exc, ModuleDisabledError):
        exc = PermissionDenied(detail=str(exc))
    elif isinstance(exc, ModuleLockedError):
        from rest_framework.exceptions import ValidationError

        exc = ValidationError({"detail": str(exc)})
    request = context.get("request")
    if request and request.path.startswith("/api/v1/staff/accounts/") and isinstance(exc, PermissionDenied):
        from apps.core.audit import record_security_event
        user = getattr(request, "user", None)
        record_security_event(request=request, actor=user if user and user.is_authenticated else None,
            action="staff.authorization.denied", result="failure", resource_type="api",
            resource_id=getattr(getattr(request, "resolver_match", None), "url_name", "") or "staff",
            metadata={"method": request.method})
    if request and request.path.startswith("/api/v1/queue/") and isinstance(exc, PermissionDenied):
        from apps.core.audit import record_security_event
        user = getattr(request, "user", None)
        from apps.identity.access import facility_for_request
        record_security_event(request=None, actor=user if user and user.is_authenticated else None,
            facility=facility_for_request(request), action="queue.authorization.denied", result="failure", resource_type="api",
            metadata={"method": request.method})
    if request and request.path.startswith("/api/v1/portal/"):
        from rest_framework.exceptions import AuthenticationFailed, NotAuthenticated
        from apps.core.audit import record_security_event
        if isinstance(exc, (PermissionDenied, AuthenticationFailed, NotAuthenticated)) or getattr(exc, "status_code", None) == 503:
            user = getattr(request, "user", None)
            route = getattr(getattr(request, "resolver_match", None), "url_name", "") or "portal"
            record_security_event(request=request, actor=user if user and user.is_authenticated else None,
                action="portal.authorization.denied", result="failure", resource_type="api",
                resource_id=route, metadata={"method": request.method})
    return drf_exception_handler(exc, context)
