from django.http import JsonResponse

from .audit_context import reset_current_user_id, set_current_user_id
from .models import Tenant
from .tenant_context import apply_rls_tenant_id, reset_current_tenant_id, set_current_tenant_id


class AuditUserMiddleware:
    """Remember the session user for the length of one request and always
    clear it afterwards, so a worker thread never leaks one user's identity
    into the next request. Place it after AuthenticationMiddleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        user_id = user.pk if user is not None and user.is_authenticated else None
        token = set_current_user_id(user_id)
        try:
            return self.get_response(request)
        finally:
            reset_current_user_id(token)


class TenantContextMiddleware:
    """Resolve explicit tenant context (X-Tenant-Slug or authenticated staff tenant)
    and enforce PostgreSQL RLS session binding for the lifetime of the request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        slug = (request.headers.get("X-Tenant-Slug") or "").strip().lower()
        tenant = None
        if slug:
            tenant = Tenant.objects.filter(slug=slug).select_related("plan").first()
            if tenant is None:
                return JsonResponse({"detail": f"Unknown tenant '{slug}'."}, status=404)
            is_platform_path = request.path.startswith("/api/v1/platform/")
            if tenant.status == Tenant.Status.SUSPENDED and not is_platform_path:
                return JsonResponse({"detail": "This hospital tenant is suspended."}, status=403)
        else:
            user = getattr(request, "user", None)
            if user is not None and getattr(user, "is_authenticated", False):
                staff = getattr(user, "staff_profile", None)
                if staff is not None and staff.tenant_id:
                    tenant = staff.tenant
        request.tenant = tenant
        token = set_current_tenant_id(str(tenant.pk) if tenant is not None else None)
        apply_rls_tenant_id(str(tenant.pk) if tenant is not None else None)
        try:
            return self.get_response(request)
        finally:
            reset_current_tenant_id(token)
            apply_rls_tenant_id(None)