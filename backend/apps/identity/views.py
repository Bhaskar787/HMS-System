from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer, TokenObtainSerializer
from rest_framework_simplejwt.settings import api_settings as jwt_settings
from rest_framework_simplejwt.tokens import AccessToken
from rest_framework_simplejwt.views import TokenObtainPairView
from django.contrib.auth import get_user_model

from apps.core.audit import record_security_event
from .rbac_views import me_access_payload
from .models import StaffProfile
from .selectors import active_role_assignments, staff_profile_for
from .throttling import LoginIPThrottle, LoginUserThrottle
from .sessions import account_eligible, issue_tokens
from rest_framework.exceptions import AuthenticationFailed


class StaffStatusTokenSerializer(TokenObtainPairSerializer):
    def validate(self, attrs):
        # Authenticate through Django first, then verify the staff relationship.
        TokenObtainSerializer.validate(self, attrs)
        if not account_eligible(self.user, "staff"):
            raise AuthenticationFailed("Invalid account or credentials.")
        refresh = issue_tokens(self.user, "staff")
        return {"refresh": str(refresh), "access": str(refresh.access_token)}


class LoginView(TokenObtainPairView):
    """Username and password in, access and refresh tokens out. Rate limited."""

    throttle_classes = [LoginUserThrottle, LoginIPThrottle]
    serializer_class = StaffStatusTokenSerializer

    def post(self, request, *args, **kwargs):
        password = request.data.get("password", "") if hasattr(request.data, "get") else ""
        if isinstance(password, str) and (password.startswith("invite.") or
                (len(password) == 8 and password.isascii() and password.isdigit())):
            from django.contrib.auth import authenticate
            # Preserve ordinary passwords that happen to begin with this prefix.
            if not authenticate(request=request, username=request.data.get("username"), password=password):
                return self.exchange_invitation(request)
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

    def exchange_invitation(self, request):
        import hmac
        from django.conf import settings
        from django.db import transaction
        from django.utils import timezone
        from .sessions import credential_hash, invitation_hash, issue_password_credential
        username = request.data.get("username", "")
        credential = request.data.get("password", "")
        if not isinstance(username, str) or len(username) > 150 or len(credential) > 128:
            raise AuthenticationFailed("Invalid or expired invitation.")
        authorization = None
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().filter(
                username=username, credential_purpose="invite", is_active=True, must_change_password=True
            ).first()
            if user and user.credential_expires_at and user.credential_expires_at > timezone.now():
                if user.credential_attempts < settings.STAFF_INVITE_MAX_ATTEMPTS:
                    user.credential_attempts += 1
                    digest = (credential_hash(credential) if credential.startswith("invite.")
                              else invitation_hash(user.pk, credential))
                    if (user.credential_digest and hmac.compare_digest(user.credential_digest, digest)
                            and account_eligible(user, "staff")):
                        authorization = issue_password_credential(user, "setup")
                    elif user.credential_attempts >= settings.STAFF_INVITE_MAX_ATTEMPTS:
                        user.credential_digest = None
                        user.credential_expires_at = timezone.now()
                        user.save(update_fields=["credential_attempts", "credential_digest", "credential_expires_at"])
                    else:
                        user.save(update_fields=["credential_attempts"])
        if not authorization:
            record_security_event(request=request, action="staff.invitation.exchange", result="failure",
                                  resource_type="login")
            raise AuthenticationFailed("Invalid or expired invitation. Request a new invitation.")
        record_security_event(request=request, actor=user, facility=staff_profile_for(user).facility,
                              action="staff.invitation.exchange", result="success", resource_type="user", resource_id=user.pk)
        response = Response({"setup_authorization": authorization, "expires_in": settings.STAFF_SETUP_TTL_SECONDS})
        response["Cache-Control"] = "no-store"
        return response

    def handle_exception(self, exc):
        response = super().handle_exception(exc)
        if response.status_code in (401, 429):
            record_security_event(
                request=self.request,
                actor=None,
                action="auth.login.failed",
                result="failure",
                resource_type="login",
                metadata={"status_code": response.status_code},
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
    facility_name = serializers.CharField(allow_null=True, required=False)
    tenant = serializers.JSONField(allow_null=True, required=False)
    administration = serializers.JSONField(allow_null=True)
    permissions = serializers.ListField(child=serializers.CharField())
    facility_permissions = serializers.ListField(child=serializers.CharField())
    queue_permissions = serializers.ListField(child=serializers.CharField(), required=False)
    facility_wide_scope = serializers.BooleanField(required=False)
    operational_departments = serializers.ListField(child=serializers.DictField(), required=False)
    modules = ModuleFlagSerializer(many=True)


@extend_schema(responses=MeSerializer)
@api_view(["GET"])
def me(request):
    """Return the logged-in user with roles, effective permissions and module flags."""
    user = request.user
    if user.must_change_password:
        from .access import facility_for_request
        facility = facility_for_request(request)
        return Response({
            "id": user.pk, "username": user.username, "email": "",
            "is_staff": user.is_staff, "is_superuser": user.is_superuser,
            "must_change_password": True, "staff": None, "roles": [], "facility": facility.code if facility else None,
            "administration": None, "permissions": [], "modules": [],
        })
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
