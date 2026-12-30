from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.core.audit_context import set_current_user_id
from apps.core.tenant_context import apply_rls_tenant_id, set_current_tenant_id, tenant_context
from .models import StaffProfile
from .sessions import validate_session


class AuditJWTAuthentication(JWTAuthentication):
    """Validate session generation and the account boundary on every API request."""

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is None:
            return None
        user, token = result
        # Assisted recovery is a staff-only endpoint inside the portal URL
        # namespace. All other portal endpoints retain the patient audience.
        match = getattr(request, "resolver_match", None)
        staff_recovery = (request.method == "POST" and match is not None
                          and match.url_name == "portal-recovery"
                          and request.path.startswith("/api/v1/portal/recovery/"))
        staff_lifecycle = (match is not None and request.path.startswith("/api/v1/portal/")
                           and match.url_name in {
                               "portal-account-status", "portal-account-lifecycle",
                               "portal-consent-history", "portal-consent-withdraw",
                           })
        audience = "patient" if (request.path.startswith("/api/v1/portal/")
                                 and not staff_recovery and not staff_lifecycle) else "staff"
        if audience == "staff":
            # Look up the caller's own hospital without the requested tenant's row
            # policy, which would hide the profile and skip the check below.
            with tenant_context(None):
                staff = (
                    StaffProfile.unscoped.filter(user=user)
                    .select_related("tenant", "tenant__plan")
                    .first()
                )
            req_tenant = getattr(request, "tenant", None)
            if req_tenant is not None:
                if not user.is_superuser and staff is not None and staff.tenant_id != req_tenant.pk:
                    raise PermissionDenied("Cross-tenant access is not permitted.")
            elif staff is not None and staff.tenant_id:
                request.tenant = staff.tenant
                set_current_tenant_id(str(staff.tenant_id))
                apply_rls_tenant_id(str(staff.tenant_id))
        validate_session(user, token, audience, request=request)
        if user.must_change_password and request.path not in (
            "/api/v1/auth/me/", "/api/v1/auth/password/change/",
        ):
            raise PermissionDenied("Password change required.", code="password_change_required")
        set_current_user_id(user.pk)
        return result
