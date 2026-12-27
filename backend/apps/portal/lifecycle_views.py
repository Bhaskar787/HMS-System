"""Staff-only, scoped portal and consent lifecycle endpoints."""
from drf_spectacular.utils import extend_schema
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import UserRateThrottle
from rest_framework.exceptions import PermissionDenied

from apps.patients.models import Consent, Patient
from .models import PatientAccount
from . import lifecycle_services as services


class ConfirmationInput(serializers.Serializer):
    confirmation = serializers.CharField(max_length=128, write_only=True)
    reason = serializers.ChoiceField(choices=services.REASONS)
    confirmed = serializers.BooleanField()
    password = serializers.CharField(write_only=True, trim_whitespace=False, max_length=256)


class Preview(serializers.Serializer):
    dependencies = serializers.ListField(child=serializers.CharField())
    blockers = serializers.ListField(child=serializers.CharField())
    confirmation = serializers.CharField(allow_null=True)


class Result(serializers.Serializer):
    id = serializers.CharField()
    state = serializers.CharField()


class ConsentRecord(serializers.Serializer):
    id = serializers.IntegerField(read_only=True)
    kind = serializers.ChoiceField(choices=Consent.Kind.choices)
    text_version = serializers.CharField(read_only=True)
    granted_at = serializers.DateTimeField(read_only=True)
    withdrawn_at = serializers.DateTimeField(read_only=True, allow_null=True)


class RecordInput(serializers.Serializer):
    kind = serializers.ChoiceField(choices=Consent.Kind.choices)
    attested = serializers.BooleanField()


class AccountStatus(serializers.Serializer):
    id = serializers.IntegerField(allow_null=True)
    state = serializers.CharField()
    actions = serializers.ListField(child=serializers.CharField())


class ReauthenticationThrottle(UserRateThrottle):
    scope = "portal_lifecycle_reauthentication"
    rate = "5/min"


def _patient(request, patient_id, portal=False):
    patient = Patient.objects.filter(pk=patient_id).first()
    if not patient:
        raise PermissionDenied("Record is unavailable.")
    services._staff_scope(request, patient, portal=portal)
    return patient


def _response(data, status=200):
    response = Response(data, status=status)
    response["Cache-Control"] = "no-store"
    return response


@extend_schema(responses=AccountStatus)
@api_view(["GET"])
@permission_classes([IsAuthenticated])
def account_status(request, patient_id):
    patient = _patient(request, patient_id, portal=True)
    account = PatientAccount.objects.filter(patient=patient).first()
    state = "unavailable" if not account else "active" if account.is_active else "suspended"
    if account and state == "active" and not account.is_verified and not hasattr(account, "synthetic_provenance"):
        state = "verification_required"
    if account and account.is_active and not services.consent_allows_portal(patient.pk):
        state = "consent_required"
    actions = [] if not account else ["suspend" if account.is_active else "restore"]
    return _response(AccountStatus({"id": account.pk if account else None, "state": state, "actions": actions}).data)


def _handle(request, kind, pk, action):
    if request.method == "GET":
        return _response(services.preview(request, kind, pk, action))
    serializer = ConfirmationInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    return _response(services.apply(request, kind, pk, action, **serializer.validated_data))


@extend_schema(methods=["GET"], responses=Preview)
@extend_schema(methods=["POST"], request=ConfirmationInput, responses=Result)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def account_lifecycle(request, pk, action):
    if request.method == "POST":
        throttle = ReauthenticationThrottle()
        if not throttle.allow_request(request, None):
            from rest_framework.exceptions import Throttled
            raise Throttled(wait=throttle.wait())
    return _handle(request, "account", pk, action)


@extend_schema(methods=["GET"], responses=Preview)
@extend_schema(methods=["POST"], request=ConfirmationInput, responses=Result)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def consent_withdraw(request, pk):
    if request.method == "POST":
        throttle = ReauthenticationThrottle()
        if not throttle.allow_request(request, None):
            from rest_framework.exceptions import Throttled
            raise Throttled(wait=throttle.wait())
    return _handle(request, "consent", pk, "withdraw")


@extend_schema(methods=["GET"], responses=ConsentRecord(many=True))
@extend_schema(methods=["POST"], request=RecordInput, responses=ConsentRecord)
@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def consent_history(request, patient_id):
    patient = _patient(request, patient_id)
    if request.method == "GET":
        return _response(ConsentRecord(patient.consents.order_by("-granted_at"), many=True).data)
    serializer = RecordInput(data=request.data)
    serializer.is_valid(raise_exception=True)
    consent = services.record_consent(request, patient_id, **serializer.validated_data)
    return _response(ConsentRecord(consent).data, 201)
