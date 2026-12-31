"""P3 Portal API views: online payment / deposit top-up, live e-token queue, tele-consults, record share links."""
import re

from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, authentication_classes, permission_classes, throttle_classes
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import AllowAny, BasePermission
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.core.modules import is_module_enabled
from apps.identity.access import department_for_request, facility_for_request, user_has_permission
from apps.identity.permissions import require_module, require_permission
from apps.scheduling import selectors as scheduling_selectors

from . import p3_services, serializers as s
from .access import portal_facility, validate_portal_selection
from .models import RecordShareLink
from .permissions import IsPatientAccount, account_for
from .throttling import (
    PortalPatientIPThrottle,
    PortalPatientThrottle,
    PortalPaymentThrottle,
    PortalShareReadThrottle,
)

KEY_RE = re.compile(r"[A-Za-z0-9._~-]{8,80}")


def _idempotency_key(request) -> str:
    key = request.headers.get("Idempotency-Key", "")
    if not KEY_RE.fullmatch(key):
        raise ValidationError({"detail": "An Idempotency-Key header of 8 to 80 characters is required."})
    return key


def _receipt_payload(receipt) -> dict:
    return {
        "id": receipt.pk,
        "number": receipt.number,
        "kind": receipt.kind,
        "amount": str(receipt.amount),
        "to_invoice": str(receipt.to_invoice),
        "to_deposit": str(receipt.to_deposit),
        "invoice_number": receipt.invoice.number if receipt.invoice_id else "",
        "note": receipt.note,
        "created_at": receipt.created_at,
    }


# ---------------------------------------------------------------- Online payments & IP deposit top-up

@extend_schema(responses=s.PortalBillingOverviewSerializer)
@api_view(["GET"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def billing_summary(request):
    account = account_for(request)
    facility = portal_facility()
    if not (is_module_enabled(facility, "billing") or is_module_enabled(facility, "deposits")):
        raise PermissionDenied("This portal service is currently unavailable. Please contact the hospital.")
    data = p3_services.billing_overview(facility, account)
    return Response(s.PortalBillingOverviewSerializer(data).data)


@extend_schema(
    request=s.PortalOnlineInvoicePaymentInputSerializer,
    responses={200: s.PortalReceiptSummarySerializer, 201: s.PortalReceiptSummarySerializer},
    parameters=[OpenApiParameter("Idempotency-Key", OpenApiTypes.STR, OpenApiParameter.HEADER, required=True)],
)
@api_view(["POST"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle, PortalPaymentThrottle])
def pay_invoice(request, invoice_id):
    account = account_for(request)
    key = _idempotency_key(request)
    form = s.PortalOnlineInvoicePaymentInputSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        receipt, created = p3_services.pay_invoice_online(
            account=account,
            invoice_id=invoice_id,
            gateway=form.validated_data["gateway"],
            amount=form.validated_data["amount"],
            key=key,
            request=request,
        )
    except p3_services.PortalConflict as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
    return Response(s.PortalReceiptSummarySerializer(_receipt_payload(receipt)).data,
                    status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


@extend_schema(
    request=s.PortalDepositTopupInputSerializer,
    responses={200: s.PortalReceiptSummarySerializer, 201: s.PortalReceiptSummarySerializer},
    parameters=[OpenApiParameter("Idempotency-Key", OpenApiTypes.STR, OpenApiParameter.HEADER, required=True)],
)
@api_view(["POST"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle, PortalPaymentThrottle])
def topup_deposit(request):
    account = account_for(request)
    key = _idempotency_key(request)
    form = s.PortalDepositTopupInputSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        receipt, created = p3_services.topup_deposit_online(
            account=account,
            gateway=form.validated_data["gateway"],
            amount=form.validated_data["amount"],
            key=key,
            note=form.validated_data.get("note", ""),
            request=request,
        )
    except p3_services.PortalConflict as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
    return Response(s.PortalReceiptSummarySerializer(_receipt_payload(receipt)).data,
                    status=status.HTTP_201_CREATED if created else status.HTTP_200_OK)


# ---------------------------------------------------------------- Live e-Token queue position

@extend_schema(responses=s.PortalQueueTokenSerializer(many=True))
@api_view(["GET"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def queue_tokens(request):
    account = account_for(request)
    facility = portal_facility("queue")
    rows = p3_services.patient_queue_tokens(facility, account.patient)
    return Response(s.PortalQueueTokenSerializer(rows, many=True).data)


# ---------------------------------------------------------------- Tele-consultation links

def _teleconsult_payload(session) -> dict:
    can_join, opens_at, closes_at = p3_services.teleconsult_state(session)
    return {
        "appointment_id": session.appointment_id,
        "status": session.status,
        "can_join": can_join,
        "join_opens_at": opens_at,
        "join_closes_at": closes_at,
        "teleconsult_url": session.teleconsult_url if can_join else None,
    }


@extend_schema(responses=s.TeleconsultDetailSerializer)
@api_view(["GET"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def teleconsult_detail(request, appointment_id):
    account = account_for(request)
    facility = portal_facility("appointments")
    appt = scheduling_selectors.appointment_for_patient(account.patient_id, appointment_id)
    if appt is None or appt.slot.facility_id != facility.pk or not hasattr(appt, "teleconsult_session"):
        raise NotFound("Tele-consultation session not found.")
    return Response(s.TeleconsultDetailSerializer(_teleconsult_payload(appt.teleconsult_session)).data)


@extend_schema(request=None, responses=s.TeleconsultDetailSerializer)
@api_view(["POST"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def teleconsult_join(request, appointment_id):
    account = account_for(request)
    facility = portal_facility("appointments")
    appt = scheduling_selectors.appointment_for_patient(account.patient_id, appointment_id)
    if appt is None or appt.slot.facility_id != facility.pk or not hasattr(appt, "teleconsult_session"):
        raise NotFound("Tele-consultation session not found.")
    session = appt.teleconsult_session
    payload = _teleconsult_payload(session)
    if not payload["can_join"]:
        return Response({"detail": "Tele-consultation join window is not open."}, status=status.HTTP_409_CONFLICT)
    record_security_event(
        request=request,
        actor=account.user,
        facility=facility,
        action="portal.teleconsult.joined",
        result="success",
        resource_type="teleconsult_session",
        resource_id=session.pk,
        metadata={"appointment_id": appt.pk},
    )
    return Response(s.TeleconsultDetailSerializer(payload).data)


class _StaffTeleconsultPermission(BasePermission):
    message = "Staff permission required to configure tele-consultations."

    def has_permission(self, request, view):
        facility = facility_for_request(request)
        if facility is None:
            return False
        department = department_for_request(request)
        for code in ("portal.write", "appointments.write", "emr.write"):
            if user_has_permission(request.user, code, facility=facility, department=department):
                return True
        return require_permission("appointments.write")().has_permission(request, view)


@extend_schema(request=s.TeleconsultConfigureInputSerializer, responses=s.TeleconsultDetailSerializer)
@api_view(["PUT"])
@permission_classes([require_module("portal"), require_module("appointments"), _StaffTeleconsultPermission])
def configure_teleconsult(request, appointment_id):
    facility = facility_for_request(request)
    if facility is None:
        raise PermissionDenied("Select a facility you are authorized to access.")
    form = s.TeleconsultConfigureInputSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        session = p3_services.attach_teleconsult_session(
            facility=facility,
            appointment_id=appointment_id,
            teleconsult_url=form.validated_data["teleconsult_url"],
            status=form.validated_data["status"],
            join_window_minutes_before=form.validated_data["join_window_minutes_before"],
            join_window_minutes_after=form.validated_data["join_window_minutes_after"],
            user=request.user,
            request=request,
        )
    except p3_services.PortalConflict as exc:
        return Response({"detail": str(exc)}, status=status.HTTP_409_CONFLICT)
    return Response(s.TeleconsultDetailSerializer(_teleconsult_payload(session)).data)


# ---------------------------------------------------------------- Time-limited record share links

@extend_schema(methods=["GET"], responses=s.RecordShareLinkSerializer(many=True))
@extend_schema(
    methods=["POST"],
    request=s.RecordShareLinkCreateInputSerializer,
    responses={201: s.RecordShareLinkCreatedSerializer},
)
@api_view(["GET", "POST"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def share_links(request):
    account = account_for(request)
    facility = portal_facility()
    if request.method == "GET":
        rows = RecordShareLink.objects.filter(facility=facility, patient_id=account.patient_id)[:50]
        return Response(s.RecordShareLinkSerializer(rows, many=True).data)
    form = s.RecordShareLinkCreateInputSerializer(data=request.data)
    form.is_valid(raise_exception=True)
    link, raw_token = p3_services.create_share_link(
        facility=facility,
        account=account,
        scope=form.validated_data["scope"],
        expires_in_hours=form.validated_data["expires_in_hours"],
        recipient_label=form.validated_data.get("recipient_label", ""),
        request=request,
    )
    payload = {
        **s.RecordShareLinkSerializer(link).data,
        "share_token": raw_token,
        "share_path": f"/portal/shared/{raw_token}",
    }
    return Response(s.RecordShareLinkCreatedSerializer(payload).data, status=status.HTTP_201_CREATED)


@extend_schema(request=None, responses=s.RecordShareLinkSerializer)
@api_view(["POST"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def revoke_share_link(request, link_id):
    account = account_for(request)
    facility = portal_facility()
    link = p3_services.revoke_share_link(facility=facility, account=account, link_id=link_id, request=request)
    return Response(s.RecordShareLinkSerializer(link).data)


@extend_schema(responses=s.SharedRecordPayloadSerializer)
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalShareReadThrottle])
def shared_record_public(request, token):
    validate_portal_selection(request)
    facility = portal_facility()
    data = p3_services.resolve_shared_record(facility=facility, raw_token=token, request=request)
    response = Response(s.SharedRecordPayloadSerializer(data).data)
    response["Cache-Control"] = "no-store"
    return response
