"""Patient portal API"""

from django.conf import settings
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema, inline_serializer
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes, authentication_classes
from rest_framework.exceptions import PermissionDenied
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework import serializers

from apps.core.audit import record_security_event
from apps.core.models import Facility
from apps.scheduling import selectors as scheduling_selectors
from apps.scheduling import services as scheduling
from apps.scheduling.scope import patient_scope
from apps.scheduling.serializers import SlotSerializer

from .access import portal_capabilities, portal_facility, validate_portal_selection
from .lab_reports import reports_available
from .permissions import IsPatientAccount, PortalAppointmentsEnabled, account_for
from .throttling import PortalCapabilityThrottle, PortalPatientThrottle, PortalPatientIPThrottle, PortalAvailabilityThrottle, PortalBookingThrottle, PortalCancelThrottle
from .serializers import (
    PortalAppointmentSerializer,
    PortalBookSerializer,
    PortalCancelSerializer,
    PortalDoctorSerializer,
    PortalPaidSerializer,
    PatientMeSerializer,
    PortalFreeSlotRangeQuerySerializer,
)


def _audit(request, action, result, account=None):
    record_security_event(request=request, actor=account.user if account else None,
        action=action, result=result, resource_type="patient_account", resource_id=account.pk if account else "")


def _audit_appointment(request, account, action, result, appointment=None, previous=None):
    record_security_event(request=request, actor=account.user,
        facility=account.patient.registered_facility, action=f"appointment.{action}", result=result,
        resource_type="appointment", resource_id=appointment.pk if appointment else "",
        metadata={"source": "portal", "from": previous if result == "success" else None,
                  "to": appointment.status if appointment and result == "success" else None})


@extend_schema(responses=inline_serializer(name="PortalCapabilities", fields={
    key: serializers.BooleanField() for key in (
        "portal_available", "registration_available", "appointments_available",
        "online_confirmation_available", "booking_available", "lab_reports_available",
        "queue_available", "billing_available", "deposits_available", "online_payments_available",
    )
}))
@api_view(["GET"])
@authentication_classes([])
@permission_classes([AllowAny])
@throttle_classes([PortalCapabilityThrottle])
def capabilities(request):
    validate_portal_selection(request)
    response = Response({**portal_capabilities(), "lab_reports_available": reports_available(request)})
    response["Cache-Control"] = "no-store"
    return response


@extend_schema(responses=PatientMeSerializer)
@api_view(["GET"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def me(request):
    """The logged-in patient's own details."""
    account = account_for(request)
    _audit(request, "patient.portal_profile_viewed", "success", account)
    return Response(PatientMeSerializer(account).data)


# ---------------------------------------------------------------------------
# Choose doctor and book: The patient always comes from the login.
# ---------------------------------------------------------------------------

def enforce_operation_throttle(throttle_class, request, view):
    from rest_framework.exceptions import Throttled
    throttle = throttle_class()
    if not throttle.allow_request(request, view):
        raise Throttled(wait=throttle.wait())


def _my_appointment_or_404(request, appointment_id):
    account = account_for(request)
    facility = portal_facility()
    appt = scheduling_selectors.appointment_for_patient(account.patient_id, appointment_id)
    if appt and appt.slot.facility_id != facility.pk:
        appt = None
    if appt is None:
        # Another patient's appointment looks exactly like one that doesn't exist.
        _audit_appointment(request, account, "access", "failure")
        return None, Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    return appt, None


@extend_schema(responses=PortalDoctorSerializer(many=True))
@api_view(["GET"])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle, PortalAvailabilityThrottle])
@permission_classes([IsPatientAccount, PortalAppointmentsEnabled])
def doctors(request):
    """Doctors the patient can book (they have a current schedule)."""
    facility = portal_facility("appointments")
    return Response(PortalDoctorSerializer(
        scheduling_selectors.bookable_doctors(facility_id=facility.pk), many=True,
    ).data)


@extend_schema(parameters=[PortalFreeSlotRangeQuerySerializer], responses=SlotSerializer(many=True))
@api_view(["GET"])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle, PortalAvailabilityThrottle])
@permission_classes([IsPatientAccount, PortalAppointmentsEnabled])
def free_slots(request):
    """Next 14 days of free slots (?practitioner_id=1&date_from=2026-12-20&days=14)."""
    query = PortalFreeSlotRangeQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    facility = portal_facility("appointments")
    slots = scheduling.free_slots_range(
        query.validated_data["practitioner_id"], query.validated_data["date_from"],
        days=query.validated_data["days"], facility_id=facility.pk,
    )
    return Response(SlotSerializer(slots, many=True).data)


@extend_schema(methods=["GET"], operation_id="portal_appointment_list", responses=inline_serializer(
    name="PortalAppointmentPage",
    fields={
        "count": serializers.IntegerField(),
        "next": serializers.URLField(allow_null=True),
        "previous": serializers.URLField(allow_null=True),
        "results": PortalAppointmentSerializer(many=True),
    },
))
@extend_schema(
    methods=["POST"], request=PortalBookSerializer, responses={201: PortalAppointmentSerializer},
    parameters=[OpenApiParameter("Idempotency-Key", OpenApiTypes.STR, OpenApiParameter.HEADER,
                                 description="Optional unique key for retrying the same booking.")],
)
@api_view(["GET", "POST"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def my_appointments(request):
    """GET: my appointments. POST {"slot_id": 37}: book it for me, held 10 minutes until paid."""
    account = account_for(request)
    if request.method == "GET":
        mine = scheduling_selectors.appointments_for_patient(account.patient_id).filter(slot__facility=portal_facility())
        from apps.scheduling.pagination import AppointmentPagination
        paginator = AppointmentPagination()
        page = paginator.paginate_queryset(mine, request)
        record_security_event(request=request, actor=account.user, facility=account.patient.registered_facility,
            action="appointment.history_viewed", result="success", resource_type="appointment",
            resource_id="history", metadata={"page": paginator.page.number, "results": len(page)})
        return paginator.get_paginated_response(PortalAppointmentSerializer(page, many=True).data)

    portal_facility("appointments")
    enforce_operation_throttle(PortalBookingThrottle, request, my_appointments)
    data = PortalBookSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    try:
        from apps.scheduling.booking_intents import book_with_key
        appt = book_with_key({"patient_id": account.patient_id, "slot_id": data.validated_data["slot_id"], "channel": "online"},
                             scope=patient_scope(account, request), key=request.headers.get("Idempotency-Key"))
    except PermissionDenied:
        _audit_appointment(request, account, "book", "failure")
        raise
    except scheduling.BookingError as error:
        _audit_appointment(request, account, "book", "failure")
        return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
    appt = scheduling_selectors.appointment_for_patient(account.patient_id, appt.pk)
    return Response(PortalAppointmentSerializer(appt).data, status=status.HTTP_201_CREATED)


@extend_schema(responses=PortalAppointmentSerializer)
@api_view(["GET"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def my_appointment(request, appointment_id):
    """One of my appointments (404 if it isn't mine)."""
    appt, not_found = _my_appointment_or_404(request, appointment_id)
    if not_found:
        return not_found
    _audit_appointment(request, account_for(request), "viewed", "success", appt)
    return Response(PortalAppointmentSerializer(appt).data)


@extend_schema(request=PortalCancelSerializer, responses=PortalAppointmentSerializer)
@api_view(["POST"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def cancel_my_appointment(request, appointment_id):
    """Cancel my held or booked appointment; the slot becomes free again."""
    enforce_operation_throttle(PortalCancelThrottle, request, cancel_my_appointment)
    appt, not_found = _my_appointment_or_404(request, appointment_id)
    if not_found:
        return not_found
    data = PortalCancelSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    reason = data.validated_data.get("reason") or "Cancelled by the patient online"
    account = account_for(request)
    try:
        cancelled = scheduling.cancel(appt.pk, reason, scope=patient_scope(account, request))
    except PermissionDenied:
        _audit_appointment(request, account, "cancel", "failure", appt)
        raise
    except scheduling.BookingError as error:
        _audit_appointment(request, account, "cancel", "failure", appt)
        return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
    appt = scheduling_selectors.appointment_for_patient(account_for(request).patient_id, appt.pk)
    return Response(PortalAppointmentSerializer(appt).data)


# ---------------------------------------------------------------------------
# Pay (demo for now): held -> booked. A real gateway replaces only this view.
# ---------------------------------------------------------------------------

@extend_schema(request=None, responses=PortalPaidSerializer)
@api_view(["POST"])
@permission_classes([IsPatientAccount])
@throttle_classes([PortalPatientThrottle, PortalPatientIPThrottle])
def pay_my_appointment(request, appointment_id):
    """Pay for my held appointment. Demo mode: no money moves, the booking is confirmed.
    409 if it is not held or the 10 minutes are over; 503 if demo pay is switched off."""
    enforce_operation_throttle(PortalBookingThrottle, request, pay_my_appointment)
    portal_facility("appointments")
    appt, not_found = _my_appointment_or_404(request, appointment_id)
    if not_found:
        return not_found
    if not scheduling.demo_confirmation_enabled():
        return Response({"detail": "Online payment is not available yet."}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
    if appt.status != "held":
        return Response(
            {"detail": f"Only a held appointment can be paid; this one is '{appt.status}'."},
            status=status.HTTP_409_CONFLICT,
        )
    try:
        scheduling.confirm(appt.pk, scope=patient_scope(account_for(request), request), demo=True)
    except scheduling.BookingError as error:
        _audit(request, "portal.paid", "failure", account_for(request))
        return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
    appt = scheduling_selectors.appointment_for_patient(account_for(request).patient_id, appt.pk)
    return Response(PortalPaidSerializer(appt).data)
