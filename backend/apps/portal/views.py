"""Patient portal API: register, link, log in, me. Views translate HTTP only;
the rules live in services.py."""

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.audit import record_security_event

from . import services
from .permissions import IsPatientAccount, account_for
from .serializers import (
    PatientLinkSerializer,
    PatientLoginSerializer,
    PatientMeSerializer,
    PatientRegisterSerializer,
    PatientTokensSerializer,
)
from .throttling import PortalAuthThrottle


def _refused(error):
    return Response({"detail": str(error)}, status=error.status)


def _audit(request, action, result, account=None):
    # Never the phone, email, name or UHID: only what happened and which account (report p.37).
    record_security_event(
        request=request,
        actor=account.user if account else None,
        action=action,
        result=result,
        resource_type="patient_account",
        resource_id=account.pk if account else "",
    )


def _tokens_response(account, tokens, code=status.HTTP_200_OK):
    return Response({**tokens, "account": PatientMeSerializer(account).data}, status=code)


@extend_schema(request=PatientRegisterSerializer, responses={201: PatientTokensSerializer})
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([PortalAuthThrottle])
def register(request):
    """New patient: creates the patient record (UHID) and the online login, then logs in."""
    data = PatientRegisterSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    fields = {k: v for k, v in data.validated_data.items() if k != "consent"}
    try:
        account = services.register_account(**fields)
    except services.PortalError as error:
        _audit(request, "portal.registered", "denied")
        return _refused(error)
    _audit(request, "portal.registered", "success", account)
    _, tokens = services.log_in(login=account.phone or account.email, password=fields["password"])
    return _tokens_response(account, tokens, status.HTTP_201_CREATED)


@extend_schema(request=PatientLinkSerializer, responses={201: PatientTokensSerializer})
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([PortalAuthThrottle])
def link(request):
    """Already registered at the hospital: UHID + phone/email on the record → online login."""
    data = PatientLinkSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    v = data.validated_data
    try:
        account = services.link_account(uhid=v["uhid"], login=v["login"], password=v["password"])
    except services.PortalError as error:
        _audit(request, "portal.linked", "denied")
        return _refused(error)
    _audit(request, "portal.linked", "success", account)
    _, tokens = services.log_in(login=v["login"], password=v["password"])
    return _tokens_response(account, tokens, status.HTTP_201_CREATED)


@extend_schema(request=PatientLoginSerializer, responses=PatientTokensSerializer)
@api_view(["POST"])
@permission_classes([AllowAny])
@throttle_classes([PortalAuthThrottle])
def login(request):
    """Phone or email + password → tokens. Refresh with /api/v1/auth/refresh/."""
    data = PatientLoginSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    try:
        account, tokens = services.log_in(**data.validated_data)
    except services.PortalError as error:
        _audit(request, "portal.login", "failure")
        return _refused(error)
    _audit(request, "portal.login", "success", account)
    return _tokens_response(account, tokens)


@extend_schema(responses=PatientMeSerializer)
@api_view(["GET"])
@permission_classes([IsPatientAccount])
def me(request):
    """The logged-in patient's own details."""
    return Response(PatientMeSerializer(account_for(request)).data)