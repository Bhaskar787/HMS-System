"""SimpleJWT refresh and logout with account-context and session revocation checks."""
from django.contrib.auth import get_user_model
from rest_framework.exceptions import AuthenticationFailed
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.serializers import TokenRefreshSerializer, TokenBlacklistSerializer
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenRefreshView, TokenBlacklistView

from .sessions import revoke_user_sessions, validate_session
from apps.core.audit import record_security_event

User = get_user_model()


def validated_refresh_user(raw, request=None):
    try:
        token = RefreshToken(raw)
        user = User.objects.get(pk=token.get("user_id"))
        validate_session(user, token, token.get("kind"), request=request)
    except (TokenError, User.DoesNotExist, ValueError, TypeError, AuthenticationFailed) as exc:
        raise InvalidToken("Session is no longer valid.") from exc
    return user


class SessionRefreshSerializer(TokenRefreshSerializer):
    def validate(self, attrs):
        user = validated_refresh_user(attrs["refresh"], request=self.context.get("request"))
        from rest_framework_simplejwt.tokens import RefreshToken
        if RefreshToken(attrs["refresh"]).get("kind") == "patient":
            from apps.portal.access import portal_facility
            portal_facility()
        return super().validate(attrs)


class SessionRefreshView(TokenRefreshView):
    serializer_class = SessionRefreshSerializer


class SessionLogoutSerializer(TokenBlacklistSerializer):
    def validate(self, attrs):
        # Revocation remains available when a patient facility or module is disabled.
        try:
            token = RefreshToken(attrs["refresh"])
            user = User.objects.get(pk=token.get("user_id"))
            if token.get("kind") not in ("patient", "staff") or token.get("session_version") != user.session_version:
                raise InvalidToken("Session is no longer valid.")
        except (TokenError, User.DoesNotExist, ValueError, TypeError) as exc:
            raise InvalidToken("Session is no longer valid.") from exc
        result = super().validate(attrs)
        revoke_user_sessions(user.pk)
        record_security_event(request=self.context.get("request"), actor=user,
            action="auth.session.revoked", result="success", resource_type="user",
            resource_id=user.pk, metadata={"reason": "logout"})
        return result


class SessionLogoutView(TokenBlacklistView):
    serializer_class = SessionLogoutSerializer
