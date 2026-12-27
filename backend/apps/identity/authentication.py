from rest_framework.exceptions import AuthenticationFailed, PermissionDenied
from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.core.audit_context import set_current_user_id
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
        validate_session(user, token, audience, request=request)
        if user.must_change_password and request.path not in (
            "/api/v1/auth/me/", "/api/v1/auth/password/change/",
        ):
            raise PermissionDenied("Password change required.", code="password_change_required")
        set_current_user_id(user.pk)
        return result
