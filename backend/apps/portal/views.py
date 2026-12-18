"""Patient portal API: register, link, log in, me. Views translate HTTP only;
the rules live in services.py."""

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes, throttle_classes
from rest_framework.permissions import AllowAny
from rest_framework.response import Response

from apps.core.audit import record_security_event
from apps.scheduling import selectors as scheduling_selectors
from apps.scheduling import services as scheduling
from apps.scheduling.serializers import FreeSlotQuerySerializer, SlotSerializer

from . import services
from .permissions import IsPatientAccount, account_for
from .serializers import (
    PatientLinkSerializer,
    PortalAppointmentSerializer,
    PortalBookSerializer,
    PortalCancelSerializer,
    PortalDoctorSerializer,
    PatientLoginSerializer,
    PatientMeSerializer,
    PatientRegisterSerializer,
    PatientTokensSerializer,
)
from .throttling import PortalAuthThrottle


def _refused(error):
    return Response({"detail": str(error)}, status=error.status)


def _audit(request, action, result, account=None):
    # Never the phone, email, name or UHID: only what happened and which account.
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


# ---------------------------------------------------------------------------
# Choose doctor and book: The patient always comes from the login.
# ---------------------------------------------------------------------------

def _my_appointment_or_404(request, appointment_id):
    appt = scheduling_selectors.appointment_for_patient(account_for(request).patient_id, appointment_id)
    if appt is None:
        # Another patient's appointment looks exactly like one that doesn't exist.
        return None, Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
    return appt, None


@extend_schema(responses=PortalDoctorSerializer(many=True))
@api_view(["GET"])
@permission_classes([IsPatientAccount])
def doctors(request):
    """Doctors the patient can book (they have a current schedule)."""
    return Response(PortalDoctorSerializer(scheduling_selectors.bookable_doctors(), many=True).data)


@extend_schema(parameters=[FreeSlotQuerySerializer], responses=SlotSerializer(many=True))
@api_view(["GET"])
@permission_classes([IsPatientAccount])
def free_slots(request):
    """Free slots for one doctor on one day (?practitioner_id=1&date=2026-12-20)."""
    query = FreeSlotQuerySerializer(data=request.query_params)
    query.is_valid(raise_exception=True)
    slots = scheduling.free_slots(query.validated_data["practitioner_id"], query.validated_data["date"])
    return Response(SlotSerializer(slots, many=True).data)


@extend_schema(
    methods=["GET"], responses=PortalAppointmentSerializer(many=True),
)
@extend_schema(
    methods=["POST"], request=PortalBookSerializer, responses={201: PortalAppointmentSerializer},
)
@api_view(["GET", "POST"])
@permission_classes([IsPatientAccount])
def my_appointments(request):
    """GET: my appointments. POST {"slot_id": 37}: book it for me, held 10 minutes until paid."""
    account = account_for(request)
    if request.method == "GET":
        mine = scheduling_selectors.appointments_for_patient(account.patient_id)
        return Response(PortalAppointmentSerializer(mine, many=True).data)

    data = PortalBookSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    try:
        appt = scheduling.book(account.patient_id, data.validated_data["slot_id"], channel="online")
    except scheduling.BookingError as error:
        return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
    appt = scheduling_selectors.appointment_for_patient(account.patient_id, appt.pk)
    return Response(PortalAppointmentSerializer(appt).data, status=status.HTTP_201_CREATED)


@extend_schema(responses=PortalAppointmentSerializer)
@api_view(["GET"])
@permission_classes([IsPatientAccount])
def my_appointment(request, appointment_id):
    """One of my appointments (404 if it isn't mine)."""
    appt, not_found = _my_appointment_or_404(request, appointment_id)
    return not_found or Response(PortalAppointmentSerializer(appt).data)


@extend_schema(request=PortalCancelSerializer, responses=PortalAppointmentSerializer)
@api_view(["POST"])
@permission_classes([IsPatientAccount])
def cancel_my_appointment(request, appointment_id):
    """Cancel my held or booked appointment; the slot becomes free again."""
    appt, not_found = _my_appointment_or_404(request, appointment_id)
    if not_found:
        return not_found
    data = PortalCancelSerializer(data=request.data)
    data.is_valid(raise_exception=True)
    reason = data.validated_data.get("reason") or "Cancelled by the patient online"
    try:
        scheduling.cancel(appt.pk, reason)
    except scheduling.BookingError as error:
        return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
    appt = scheduling_selectors.appointment_for_patient(account_for(request).patient_id, appt.pk)
    return Response(PortalAppointmentSerializer(appt).data)