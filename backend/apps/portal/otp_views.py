"""Public OTP entry points and staff-authorized in-person recovery."""
from django.conf import settings
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.identity.permissions import require_module, require_permission
from apps.identity.access import facility_for_request
from apps.core.audit import record_security_event
from apps.patients.models import Patient
from .access import portal_facility, validate_portal_selection
from .models import OTPChallenge
from .otp import OTPError, consume_challenge, mobile_number, start_challenge
from .patient_otp import (RECOVERY_REASONS, authorize_recovery, complete_link, complete_login,
                          complete_registration, link_candidate, verified_account_for_phone)
from .serializers import PatientTokensSerializer
from .throttling import PortalAuthThrottle
from .local_sms import local_provider_enabled
from .patient_otp import phone_conflicts
from .models import PatientAccount


class MobileInput(serializers.Serializer):
    phone = serializers.CharField(max_length=30)


class ConsentInput(serializers.Serializer):
    consent = serializers.BooleanField()

    def validate_consent(self, value):
        if not value:
            raise serializers.ValidationError("Consent is required.")
        return value


class RegistrationInput(MobileInput, ConsentInput):
    name = serializers.CharField(max_length=200)
    sex = serializers.ChoiceField(choices=Patient.Sex.choices)
    dob = serializers.DateField()
    email = serializers.EmailField(required=False, allow_blank=True)

    def validate_dob(self, value):
        if value > timezone.localdate():
            raise serializers.ValidationError("Date of birth cannot be in the future.")
        return value


class LinkInput(MobileInput, ConsentInput):
    uhid = serializers.CharField(max_length=30)
    recovery_ticket = serializers.CharField(max_length=100, required=False, allow_blank=True, write_only=True)


class VerifyInput(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    purpose = serializers.ChoiceField(choices=OTPChallenge.Purpose.choices)
    code = serializers.RegexField(r"^[0-9]{6}$", write_only=True)


class RecoveryInput(MobileInput):
    reason = serializers.ChoiceField(choices=RECOVERY_REASONS)
    in_person_verified = serializers.BooleanField()


class ChallengeOutput(serializers.Serializer):
    challenge_id = serializers.UUIDField()
    expires_in = serializers.IntegerField()
    resend_after = serializers.IntegerField()


class RecoveryOutput(serializers.Serializer):
    recovery_ticket = serializers.CharField()
    expires_in = serializers.IntegerField()


def reply(data, status=200):
    response = Response(data, status=status)
    response["Cache-Control"] = "no-store"
    return response


def failure(error):
    response = reply({"detail": str(error), "retry_after": error.retry_after}, error.status)
    if error.retry_after:
        response["Retry-After"] = str(error.retry_after)
    return response


@extend_schema(request=RegistrationInput, responses={202: ChallengeOutput})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalAuthThrottle])
def register(request):
    validate_portal_selection(request)
    facility = portal_facility("registration")
    data = RegistrationInput(data=request.data)
    data.is_valid(raise_exception=True)
    values = dict(data.validated_data)
    try:
        values["phone"] = mobile_number(values["phone"])
        values.pop("consent")
        values["consent_version"] = settings.PORTAL_PRIVACY_NOTICE_VERSION
        values["facility_id"] = facility.pk
        deliverable = True
        if local_provider_enabled():
            deliverable = not (phone_conflicts(values["phone"]) or
                (values.get("email") and PatientAccount.objects.filter(email=values["email"]).exists()))
        return reply(start_challenge(purpose="register", phone=values["phone"], payload=values,
                                     deliverable=deliverable, request=request), 202)
    except OTPError as error:
        return failure(error)


@extend_schema(request=LinkInput, responses={202: ChallengeOutput})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalAuthThrottle])
def link(request):
    validate_portal_selection(request)
    facility = portal_facility("registration")
    data = LinkInput(data=request.data)
    data.is_valid(raise_exception=True)
    try:
        if local_provider_enabled():
            raise OTPError("Local synthetic verification cannot link existing accounts.", 403)
        values = data.validated_data
        phone = mobile_number(values["phone"])
        # The same response is returned for unknown, ambiguous and ineligible records.
        candidate = link_candidate(values["uhid"], phone, values.get("recovery_ticket", "")) if len(settings.PORTAL_OTP_HMAC_KEY) >= 32 else None
        if candidate:
            candidate["consent_version"] = settings.PORTAL_PRIVACY_NOTICE_VERSION
        return reply(start_challenge(purpose="link", phone=phone, payload={"phone": phone, "facility_id": facility.pk, **(candidate or {})},
                                     deliverable=bool(candidate), request=request), 202)
    except OTPError as error:
        return failure(error)


@extend_schema(request=MobileInput, responses={202: ChallengeOutput})
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalAuthThrottle])
def login(request):
    validate_portal_selection(request)
    facility = portal_facility()
    data = MobileInput(data=request.data)
    data.is_valid(raise_exception=True)
    try:
        phone = mobile_number(data.validated_data["phone"])
        account = verified_account_for_phone(phone)
        return reply(start_challenge(purpose="login", phone=phone,
            payload={"phone": phone, "facility_id": facility.pk, "account_id": account.pk if account else None,
                     "session_version": account.user.session_version if account else None},
            deliverable=bool(account), request=request), 202)
    except OTPError as error:
        return failure(error)


@extend_schema(request=VerifyInput, responses=PatientTokensSerializer)
@api_view(["POST"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalAuthThrottle])
def verify(request):
    validate_portal_selection(request)
    portal_facility()
    data = VerifyInput(data=request.data)
    data.is_valid(raise_exception=True)
    values = data.validated_data
    if values["purpose"] in ("register", "link"):
        portal_facility("registration")
    def finish(payload):
        facility = portal_facility(*(("registration",) if values["purpose"] in ("register", "link") else ()), lock=True)
        if payload.get("facility_id") != facility.pk:
            raise OTPError()
        if values["purpose"] == "register":
            return complete_registration(payload)
        if values["purpose"] == "link":
            return complete_link(payload, request)
        return complete_login(payload)
    try:
        account, tokens = consume_challenge(challenge_id=values["challenge_id"], purpose=values["purpose"],
            code=values["code"], request=request, complete=finish)
        action = {"register": "portal.account.activated", "link": "portal.linked",
                  "login": "portal.login"}[values["purpose"]]
        record_security_event(request=request, actor=account.user, facility=account.patient.registered_facility,
            action=action, result="success", resource_type="patient_account", resource_id=account.pk)
        return reply({**tokens, "account": PatientTokensSerializer({**tokens, "account": account}).data["account"]})
    except OTPError as error:
        return failure(error)


@extend_schema(request=RecoveryInput, responses={201: RecoveryOutput})
@api_view(["POST"])
@permission_classes([require_module("registration"), require_module("portal"),
                     require_permission("registration.write"), require_permission("portal.recover_account")])
def recovery(request, patient_id):
    validate_portal_selection(request)
    portal_facility("registration")
    data = RecoveryInput(data=request.data)
    data.is_valid(raise_exception=True)
    try:
        ticket = authorize_recovery(request, patient_id, data.validated_data["phone"],
            data.validated_data["reason"], data.validated_data["in_person_verified"])
        return reply({"recovery_ticket": ticket, "expires_in": 86400}, 201)
    except OTPError as error:
        record_security_event(request=request, actor=request.user, facility=facility_for_request(request),
            action="portal.recovery.denied", result="failure", resource_type="assisted_verification",
            metadata={"reason": data.validated_data["reason"], "outcome": "denied",
                      "verified_at": timezone.now().isoformat()})
        return failure(error)
