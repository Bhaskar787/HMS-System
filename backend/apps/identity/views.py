from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.response import Response
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import AccessToken
from rest_framework_simplejwt.views import TokenObtainPairView
from django.contrib.auth import get_user_model

from apps.core.audit import record_security_event
from .rbac_views import me_access_payload
from .models import StaffProfile
from .selectors import active_role_assignments, staff_profile_for
from .throttling import LoginIPThrottle, LoginUserThrottle


class StaffStatusTokenSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        data = super().validate(attrs)
        staff = staff_profile_for(self.user)
        if staff is not None and (staff.status != StaffProfile.Status.ACTIVE or not staff.facility.is_active):
            raise AuthenticationFailed("Staff access is inactive.", code="staff_inactive")
        return data


class LoginView(TokenObtainPairView):
    """Username and password in, access and refresh tokens out. Rate limited."""

    throttle_classes = [LoginUserThrottle, LoginIPThrottle]
    serializer_class = StaffStatusTokenSerializer

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        token = AccessToken(response.data["access"])
        user = get_user_model().objects.get(pk=token[jwt_settings.USER_ID_CLAIM])
        staff = staff_profile_for(user)
        record_security_event(
            request=request,
            actor=user,
            facility=staff.facility if staff is not None else None,
            action="auth.login.succeeded",
            result="success",
            resource_type="user",
            resource_id=user.pk,
            metadata={},
        )
        return response

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        if response.status_code in (401, 429):
            username = self.request.data.get("username", "")
            record_security_event(
                request=self.request,
                actor=None,
                action="auth.login.failed",
                result="failure",
                resource_type="login",
                metadata={"username": str(username)[:150], "status_code": response.status_code},
            )
        return response


class StaffSummarySerializer(serializers.Serializer):
    staff_code = serializers.CharField()
    full_name = serializers.CharField()
    designation = serializers.CharField()
    facility = serializers.CharField(source="facility.code")
    department = serializers.CharField(source="department.code", allow_null=True, default=None)


class RoleSummarySerializer(serializers.Serializer):
    role = serializers.CharField(source="group.name")
    facility = serializers.CharField(source="facility.code")
    department = serializers.CharField(source="department.code", allow_null=True, default=None)
    valid_from = serializers.DateField()
    valid_to = serializers.DateField(allow_null=True)


class ModuleFlagSerializer(serializers.Serializer):
    code = serializers.CharField()
    name = serializers.CharField()
    domain = serializers.CharField()
    phase = serializers.CharField()
    always_on = serializers.BooleanField()
    is_enabled = serializers.BooleanField()


class MeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    email = serializers.EmailField()
    is_staff = serializers.BooleanField()
    is_superuser = serializers.BooleanField()
    must_change_password = serializers.BooleanField()
    staff = StaffSummarySerializer(allow_null=True)
    roles = RoleSummarySerializer(many=True)
    facility = serializers.CharField(allow_null=True)
    permissions = serializers.ListField(child=serializers.CharField())
    modules = ModuleFlagSerializer(many=True)


@extend_schema(responses=MeSerializer)
@api_view(["GET"])
def me(request):
    """Return the logged-in user with roles, effective permissions and module flags."""
    user = request.user
    data = {
        "id": user.id,
        "username": user.username,
        "email": user.email,
        "is_staff": user.is_staff,
        "is_superuser": user.is_superuser,
        "must_change_password": user.must_change_password,
        "staff": staff_profile_for(user),
        "roles": list(active_role_assignments(user)),
        **me_access_payload(request),
    }
    return Response(MeSerializer(data).data)
