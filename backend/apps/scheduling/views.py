"""Scheduling API. Views only translate HTTP to and from services.py;
all booking rules live in services.py."""

import uuid

from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.permissions import require_module, require_permission

from . import services
from .models import Appointment
from .serializers import (
    AppointmentSerializer,
    BookSerializer,
    CancelSerializer,
    FreeSlotQuerySerializer,
    RescheduleSerializer,
    SlotSerializer,
)

# Same pattern as the patients API: the "appointments" module must be switched on
# for the facility (X-Facility-Code header), and the user's role must allow it.
CAN_READ = [require_module("appointments"), require_permission("appointments.read")]
CAN_WRITE = [require_module("appointments"), require_permission("appointments.write")]
# Starting and finishing a consultation is clinical work: doctors (emr.write), not front office.
CAN_TREAT = [require_module("appointments"), require_permission("emr.write")]


def refused(error):
    """A booking rule said no: 409 Conflict with the reason."""
    return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)


class FreeSlotsView(APIView):
    permission_classes = CAN_READ

    @extend_schema(parameters=[FreeSlotQuerySerializer], responses=SlotSerializer(many=True))
    def get(self, request):
        """List free slots for one doctor on one day."""
        query = FreeSlotQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        slots = services.free_slots(query.validated_data["practitioner_id"], query.validated_data["date"])
        return Response(SlotSerializer(slots, many=True).data)


class AppointmentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """List, view and book appointments, and move them through their statuses."""

    serializer_class = AppointmentSerializer

    def get_permissions(self):
        """Looking needs 'read'; booking and desk actions need 'write';
        starting and finishing a consultation needs the doctor's 'emr.write'."""
        if self.action in ("list", "retrieve"):
            rules = CAN_READ
        elif self.action in ("start_consultation", "complete"):
            rules = CAN_TREAT
        else:
            rules = CAN_WRITE
        return [rule() for rule in rules]

    def get_queryset(self):
        qs = Appointment.objects.select_related("slot")
        patient_id = self.request.query_params.get("patient_id")
        if patient_id:
            try:
                uuid.UUID(patient_id)        # patient ids are UUIDs now; a bad one matches nothing
            except ValueError:
                return qs.none()
        date = self.request.query_params.get("date")
        if patient_id:
            qs = qs.filter(patient_id=patient_id)
        if date:
            qs = qs.filter(appointment_date=date)
        return qs

    @extend_schema(request=BookSerializer, responses={201: AppointmentSerializer})
    def create(self, request):
        """Book a slot. Online bookings are held for 10 minutes; others are booked at once."""
        data = BookSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        try:
            appt = services.book(**data.validated_data)
        except services.BookingError as error:
            return refused(error)
        return Response(AppointmentSerializer(appt).data, status=status.HTTP_201_CREATED)

    def _run(self, func, *args):
        appt = self.get_object()  # 404 if the id doesn't exist
        try:
            appt = func(appt.id, *args)
        except services.BookingError as error:
            return refused(error)
        return Response(AppointmentSerializer(appt).data)

    # --- desk actions (front office: appointments.write) ---

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        """Held to booked (after online payment). 409 if the 10 minutes are over."""
        return self._run(services.confirm)

    @extend_schema(request=CancelSerializer, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """Cancel a held or booked appointment; the slot becomes free again."""
        data = CancelSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._run(services.cancel, data.validated_data["reason"])
    
    @extend_schema(request=RescheduleSerializer, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"])
    def reschedule(self, request, pk=None):
        """Move a booked appointment to another slot. Returns the NEW appointment;
        the old one becomes 'rescheduled'. 409 if the new slot can't be booked."""
        data = RescheduleSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        return self._run(services.reschedule, data.validated_data["slot_id"])

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"], url_path="check-in")
    def check_in(self, request, pk=None):
        """Patient has arrived at the desk (booked -> checked in)."""
        return self._run(services.check_in)

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"], url_path="no-show")
    def no_show(self, request, pk=None):
        """Patient booked but didn't come. Only 30 minutes or more after the slot starts."""
        return self._run(services.mark_no_show)

    # --- consultation (doctor: emr.write) ---

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"], url_path="start-consultation")
    def start_consultation(self, request, pk=None):
        """Doctor calls the patient in (checked in -> in consultation)."""
        return self._run(services.start_consultation)

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"])
    def complete(self, request, pk=None):
        """Doctor finishes the consultation (in consultation -> completed)."""
        return self._run(services.complete)