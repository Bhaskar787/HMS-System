from rest_framework_simplejwt.authentication import JWTAuthentication

from apps.core.audit_context import set_current_user_id


class AuditJWTAuthentication(JWTAuthentication):
    """JWT authentication that also tells AuditedModel who is acting, so
    created_by / updated_by are filled for API calls. The value is cleared
    when the request ends by AuditUserMiddleware."""

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is not None:
            set_current_user_id(result[0].pk)
        return result