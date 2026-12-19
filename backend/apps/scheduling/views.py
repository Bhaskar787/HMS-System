"""Scheduling API. Views only translate HTTP to and from services.py;
all booking rules live in services.py."""

import uuid

from django.db.models import Count, Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import Department
from apps.core.audit import record_security_event
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.identity.permissions import require_module, require_permission
from apps.identity.access import department_for_request, facility_for_request
from apps.identity.selectors import active_role_assignments

from . import services
from .models import Appointment
from .serializers import (
    AppointmentSerializer,
    BookSerializer,
    CancelSerializer,
    FreeSlotQuerySerializer,
    RescheduleSerializer,
    PractitionerChoiceSerializer,
    SchedulingDepartmentSerializer,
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
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        scoped_department = department_for_request(request)
        slots = services.free_slots(
            query.validated_data["practitioner_id"], query.validated_data["date"], facility_id=facility.pk
        )
        if scoped_department is not None:
            slots = slots.filter(department=scoped_department)
        return Response(SlotSerializer(slots, many=True).data)


class SchedulingDepartmentsView(APIView):
    """Departments that have schedulable practitioners at this facility."""
    permission_classes = CAN_READ

    def get(self, request):
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        scoped_department = department_for_request(request)
        active_registration = Q(staff__practitioner__valid_until__isnull=True) | Q(
            staff__practitioner__valid_until__gte=timezone.localdate()
        )
        schedule_validity = Q(staff__practitioner__doctor_schedules__valid_to__isnull=True) | Q(
            staff__practitioner__doctor_schedules__valid_to__gte=timezone.localdate()
        )
        departments = Department.objects.filter(
            facility=facility, is_active=True, staff__status=StaffProfile.Status.ACTIVE,
            staff__practitioner__isnull=False, staff__practitioner__doctor_schedules__is_active=True,
        ).filter(active_registration, schedule_validity).annotate(
            practitioner_count=Count("staff__practitioner", distinct=True)
        ).order_by("name")
        if scoped_department is not None:
            departments = departments.filter(pk=scoped_department.pk)
        return Response(SchedulingDepartmentSerializer(departments, many=True).data)


class SchedulingPractitionersView(APIView):
    """Search active, currently registered practitioners within the selected facility."""
    permission_classes = CAN_READ

    def get(self, request):
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        scoped_department = department_for_request(request)
        practitioners = PractitionerProfile.objects.filter(
            staff__facility=facility,
            staff__status=StaffProfile.Status.ACTIVE,
            doctor_schedules__facility=facility,
            doctor_schedules__is_active=True,
        ).filter(Q(valid_until__isnull=True) | Q(valid_until__gte=timezone.localdate())).filter(
            Q(doctor_schedules__valid_to__isnull=True) | Q(doctor_schedules__valid_to__gte=timezone.localdate())
        ).distinct()
        department_code = request.query_params.get("department_code")
        if department_code:
            practitioners = practitioners.filter(staff__department__code=department_code, staff__department__facility=facility)
        if scoped_department is not None:
            practitioners = practitioners.filter(doctor_schedules__department=scoped_department)
        search = request.query_params.get("q", "").strip()
        if search:
            practitioners = practitioners.filter(
                Q(staff__full_name__icontains=search) | Q(specialty__icontains=search)
            )
        practitioners = practitioners.select_related("staff", "staff__department").order_by("staff__full_name")[:100]
        return Response(PractitionerChoiceSerializer(practitioners, many=True).data)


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
        qs = Appointment.objects.select_related("slot__department", "patient", "practitioner__staff")
        facility = facility_for_request(self.request)
        if facility is None:
            return qs.none()
        qs = qs.filter(
            slot__facility=facility,
            patient__registered_facility=facility,
            patient__is_restricted=False,
        ).exclude(patient__status="merged")
        scoped_department = department_for_request(self.request)
        if scoped_department is not None:
            qs = qs.filter(slot__department=scoped_department)
        doctor_assignment = active_role_assignments(self.request.user).filter(
            facility=facility, group__name="Doctor"
        ).exists()
        practitioner_id = PractitionerProfile.objects.filter(
            staff__user=self.request.user, staff__facility=facility,
            staff__status=StaffProfile.Status.ACTIVE,
        ).values_list("pk", flat=True).first()
        if self.action in ("start_consultation", "complete"):
            # Consultation work is always assigned to the authenticated doctor's
            # own registered practitioner profile. No UI visibility is trusted.
            if not doctor_assignment or practitioner_id is None:
                return qs.none()
            qs = qs.filter(practitioner_id=practitioner_id)
        elif doctor_assignment and not self._can_manage_facility_appointments(facility, scoped_department):
            if practitioner_id is None:
                return qs.none()
            qs = qs.filter(practitioner_id=practitioner_id)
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
        practitioner_id = self.request.query_params.get("practitioner_id")
        if practitioner_id:
            qs = qs.filter(practitioner_id=practitioner_id)
        department_code = self.request.query_params.get("department_code")
        if department_code:
            qs = qs.filter(slot__department__code=department_code, slot__department__facility=facility)
        appointment_status = self.request.query_params.get("status")
        if appointment_status:
            qs = qs.filter(status=appointment_status)
        patient_q = self.request.query_params.get("patient_q", "").strip()
        if patient_q:
            qs = qs.filter(Q(patient__name__icontains=patient_q) | Q(patient__uhid__icontains=patient_q))
        return qs

    def _can_manage_facility_appointments(self, facility, department):
        from apps.identity.access import user_has_permission

        return any(user_has_permission(
            self.request.user, code, facility=facility, department=department
        ) for code in ("appointments.write", "admin.write"))

    def _audit_transition(self, request, appointment, action):
        record_security_event(
            request=request,
            actor=request.user,
            facility=appointment.slot.facility,
            action=action,
            result="success",
            resource_type="appointment",
            resource_id=appointment.pk,
            metadata={"status": appointment.status},
        )

    @extend_schema(request=BookSerializer, responses={201: AppointmentSerializer})
    def create(self, request):
        """Book a slot. Online bookings are held for 10 minutes; others are booked at once."""
        data = BookSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        try:
            appt = services.book(**data.validated_data, facility_id=facility.pk)
        except services.BookingError as error:
            return refused(error)
        self._audit_transition(request, appt, "appointment.booked")
        return Response(AppointmentSerializer(appt).data, status=status.HTTP_201_CREATED)

    def _run(self, func, *args):
        appt = self.get_object()  # 404 if the id doesn't exist
        try:
            appt = func(appt.id, *args)
        except services.BookingError as error:
            return refused(error)
        action_name = {"mark_no_show": "no_show", "start_consultation": "consultation_started"}.get(
            self.action, self.action
        )
        self._audit_transition(self.request, appt, f"appointment.{action_name}")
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
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        return self._run(
            lambda appointment_id, slot_id: services.reschedule(appointment_id, slot_id, facility_id=facility.pk),
            data.validated_data["slot_id"],
        )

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
