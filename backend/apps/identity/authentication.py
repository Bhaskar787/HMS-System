from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework.exceptions import AuthenticationFailed

from apps.core.audit_context import set_current_user_id
from .models import StaffProfile


class AuditJWTAuthentication(JWTAuthentication):
    """JWT authentication that also tells AuditedModel who is acting, so
    created_by / updated_by are filled for API calls. The value is cleared
    when the request ends by AuditUserMiddleware."""

    def authenticate(self, request):
        result = super().authenticate(request)
        if result is not None:
            set_current_user_id(result[0].pk)
        return result

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        try:
            staff = user.staff_profile
        except StaffProfile.DoesNotExist:
            return user
        if staff.status != staff.Status.ACTIVE or not staff.facility.is_active:
            raise AuthenticationFailed("Staff access is inactive.", code="staff_inactive")
        return user
