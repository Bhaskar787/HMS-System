from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView

from .selectors import active_role_assignments, staff_profile_for
from .throttling import LoginIPThrottle, LoginUserThrottle


class LoginView(TokenObtainPairView):
    """Username and password in, access and refresh tokens out. Rate limited."""

    throttle_classes = [LoginUserThrottle, LoginIPThrottle]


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


class MeSerializer(serializers.Serializer):
    id = serializers.IntegerField()
    username = serializers.CharField()
    email = serializers.EmailField()
    is_staff = serializers.BooleanField()
    is_superuser = serializers.BooleanField()
    must_change_password = serializers.BooleanField()
    staff = StaffSummarySerializer(allow_null=True)
    roles = RoleSummarySerializer(many=True)


@extend_schema(responses=MeSerializer)
@api_view(["GET"])
def me(request):
    """Return the logged-in user with their staff record and today's roles."""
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
    }
    return Response(MeSerializer(data).data)