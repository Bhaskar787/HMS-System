"""Scheduling API. Views only translate HTTP to and from services.py;
all booking rules live in services.py."""

import uuid
from functools import cached_property

from django.db.models import Count, Q
from django.utils import timezone
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import Department
from apps.core.audit import record_security_event
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.identity.permissions import require_module, require_permission
from apps.identity.access import department_for_request, facility_for_request
from apps.identity.selectors import active_role_assignments

from . import services
from .scope import staff_scope
from .selectors import bookable_doctors
from .models import Appointment
from .serializers import (
    AppointmentSerializer,
    AppointmentFilterSerializer,
    AppointmentFilterOptionsSerializer,
    BookSerializer,
    CancelSerializer,
    FreeSlotQuerySerializer,
    FreeSlotRangeQuerySerializer,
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
        scope = staff_scope(request, "appointments.read")
        slots = services.free_slots(
            query.validated_data["practitioner_id"], query.validated_data["date"], facility_id=facility.pk
        )
        if scope.department_id is not None:
            slots = slots.filter(department_id=scope.department_id)
        return Response(SlotSerializer(slots, many=True).data)


class FreeSlotRangeView(APIView):
    permission_classes = CAN_READ

    @extend_schema(parameters=[FreeSlotRangeQuerySerializer], responses=SlotSerializer(many=True))
    def get(self, request):
        query = FreeSlotRangeQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        values = query.validated_data
        slots = services.free_slots_range(values["practitioner_id"], values["date_from"], values["days"], facility.pk)
        scope = staff_scope(request, "appointments.read")
        if scope.department_id is not None:
            slots = slots.filter(department_id=scope.department_id)
        return Response(SlotSerializer(slots.select_related("practitioner__staff", "department"), many=True).data)


class SchedulingDepartmentsView(APIView):
    """Departments that have schedulable practitioners at this facility."""
    permission_classes = CAN_READ

    @extend_schema(responses=SchedulingDepartmentSerializer(many=True))
    def get(self, request):
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        scope = staff_scope(request, "appointments.read")
        from .selectors import available_slots
        slots = available_slots().filter(facility=facility)
        if scope.department_id is not None:
            slots = slots.filter(department_id=scope.department_id)
        departments = Department.objects.filter(pk__in=slots.values("department_id")).annotate(
            practitioner_count=Count("schedule_slots__practitioner", filter=Q(schedule_slots__pk__in=slots.values("pk")), distinct=True)
        ).order_by("name")
        return Response(SchedulingDepartmentSerializer(departments, many=True).data)


class SchedulingPractitionersView(APIView):
    """Search active, currently registered practitioners within the selected facility."""
    permission_classes = CAN_READ

    @extend_schema(responses=PractitionerChoiceSerializer(many=True), parameters=[
        OpenApiParameter("q", OpenApiTypes.STR, description="Name or specialty search."),
        OpenApiParameter("department_code", OpenApiTypes.STR, description="Filter by department code."),
    ])
    def get(self, request):
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        scope = staff_scope(request, "appointments.read")
        from .selectors import available_slots
        slots = available_slots().filter(facility=facility)
        if scope.department_id is not None:
            slots = slots.filter(department_id=scope.department_id)
        department_code = request.query_params.get("department_code")
        if department_code:
            slots = slots.filter(department__code=department_code)
        search = request.query_params.get("q", "").strip()
        if search:
            slots = slots.filter(
                Q(practitioner__staff__full_name__icontains=search) | Q(practitioner__specialty__icontains=search)
            )
        rows = slots.order_by("practitioner__staff__full_name", "department_id").values(
            "practitioner_id", "practitioner__staff__full_name", "practitioner__staff__designation",
            "practitioner__specialty", "department_id", "department__name").distinct()[:100]
        return Response([{"id": r["practitioner_id"], "name": r["practitioner__staff__full_name"],
            "designation": r["practitioner__staff__designation"], "specialty": r["practitioner__specialty"],
            "department_id": r["department_id"], "department_name": r["department__name"]} for r in rows])


class AppointmentViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """List, view and book appointments, and move them through their statuses."""

    serializer_class = AppointmentSerializer
    from .pagination import AppointmentPagination
    pagination_class = AppointmentPagination

    def get_permissions(self):
        """Looking needs 'read'; booking and desk actions need 'write';
        starting and finishing a consultation needs the doctor's 'emr.write'."""
        if self.action in ("list", "retrieve", "filter_options"):
            rules = CAN_READ
        elif self.action in ("start_consultation", "complete"):
            rules = CAN_TREAT
        else:
            rules = CAN_WRITE
        return [rule() for rule in rules]

    def get_queryset(self):
        if self.action == "list":
            filters = AppointmentFilterSerializer(data=self.request.query_params)
            filters.is_valid(raise_exception=True)
            validated_filters = filters.validated_data
        else:
            validated_filters = {}
        qs = Appointment.objects.select_related("slot__department", "patient", "practitioner__staff")
        facility = facility_for_request(self.request)
        if facility is None:
            return qs.none()
        qs = qs.filter(
            slot__facility=facility,
            patient__registered_facility=facility,
            patient__is_restricted=False,
        ).exclude(patient__status="merged")
        if self.action in ("list", "retrieve", "filter_options"):
            scope = staff_scope(self.request, "appointments.read")
            scoped_department = Department.objects.filter(pk=scope.department_id).first() if scope.department_id else None
        else:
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
        date = validated_filters.get("date")
        if patient_id:
            qs = qs.filter(patient_id=patient_id)
        if date:
            qs = qs.filter(appointment_date=date)
        practitioner_id = validated_filters.get("practitioner_id")
        if practitioner_id:
            qs = qs.filter(practitioner_id=practitioner_id)
        department_code = validated_filters.get("department_code")
        if department_code:
            qs = qs.filter(slot__department__code=department_code, slot__department__facility=facility)
        appointment_status = validated_filters.get("status")
        if appointment_status:
            qs = qs.filter(status=appointment_status)
        elif validated_filters.get("hide_cancelled"):
            qs = qs.exclude(status__in=[
                Appointment.Status.CANCELLED, Appointment.Status.EXPIRED, Appointment.Status.RESCHEDULED])
        patient_q = validated_filters.get("patient_q", "")
        if patient_q:
            qs = qs.filter(Q(patient__name__icontains=patient_q) | Q(patient__uhid__icontains=patient_q))
        if self.action != "list":
            return qs
        if validated_filters.get("order") == "time":
            return qs.order_by("slot__start_at", "pk")
        return qs.order_by("-created_at", "-pk")

    @extend_schema(responses=AppointmentFilterOptionsSerializer, description="Authorized historical appointment filter choices.")
    @action(detail=False, methods=["get"], url_path="filter-options")
    def filter_options(self, request):
        from .serializers import AppointmentFilterOptionsSerializer
        records = self.get_queryset()
        departments = list(records.order_by().values("slot__department_id", "slot__department__code",
            "slot__department__name").distinct())
        doctors = list(records.order_by().values("practitioner_id", "practitioner__staff__full_name",
            "slot__department_id").distinct())
        data = {
            "departments": sorted(({"id": d["slot__department_id"], "code": d["slot__department__code"],
                "name": d["slot__department__name"], "practitioner_count": 0} for d in departments), key=lambda d: d["name"]),
            "practitioners": sorted(({"id": d["practitioner_id"], "name": d["practitioner__staff__full_name"],
                "department_id": d["slot__department_id"]} for d in doctors), key=lambda d: d["name"]),
        }
        return Response(AppointmentFilterOptionsSerializer(data).data)

    def _audit_read(self, request, resource_id, metadata):
        record_security_event(request=request, actor=request.user, facility=facility_for_request(request),
            action="appointment.viewed" if self.action == "retrieve" else "appointment.listed",
            result="success", resource_type="appointment", resource_id=resource_id, metadata=metadata)

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)
        department = department_for_request(request)
        self._audit_read(request, "list", {"department_id": department.pk if department else None,
            "page": int(request.query_params.get("page", 1)), "results": len(response.data["results"])})
        return response

    def retrieve(self, request, *args, **kwargs):
        response = super().retrieve(request, *args, **kwargs)
        self._audit_read(request, kwargs["pk"], {})
        return response

    @cached_property
    def clinical_practitioner_id(self):
        from apps.identity.access import user_has_permission

        facility = facility_for_request(self.request)
        department = department_for_request(self.request)
        if not facility or not user_has_permission(self.request.user, "emr.write", facility=facility, department=department):
            return None
        if not active_role_assignments(self.request.user).filter(facility=facility, group__name="Doctor").exists():
            return None
        return PractitionerProfile.objects.filter(staff__user=self.request.user, staff__facility=facility, staff__status=StaffProfile.Status.ACTIVE).values_list("pk", flat=True).first()

    def can_treat_appointment(self, appointment):
        return self.clinical_practitioner_id == appointment.practitioner_id

    def _can_manage_facility_appointments(self, facility, department):
        from apps.identity.access import user_has_permission

        return any(user_has_permission(
            self.request.user, code, facility=facility, department=department
        ) for code in ("appointments.write", "admin.write"))

    def _audit_denial(self, action, resource_id=""):
        record_security_event(request=self.request, actor=self.request.user,
            facility=facility_for_request(self.request), action=f"appointment.{action}",
            result="failure", resource_type="appointment", resource_id=resource_id)

    @extend_schema(request=BookSerializer, responses={201: AppointmentSerializer},
        parameters=[OpenApiParameter("Idempotency-Key", OpenApiTypes.STR, OpenApiParameter.HEADER,
                                     description="Optional unique key for retrying the same booking.")])
    def create(self, request):
        """Book a slot. Online bookings are held for 10 minutes; others are booked at once."""
        data = BookSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        facility = facility_for_request(request)
        if facility is None:
            return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)
        try:
            from .booking_intents import book_with_key
            appt = book_with_key(data.validated_data, scope=staff_scope(request), key=request.headers.get("Idempotency-Key"))
        except PermissionDenied:
            self._audit_denial("book")
            raise
        except services.BookingError as error:
            self._audit_denial("book")
            return refused(error)
        return Response(self.get_serializer(appt).data, status=status.HTTP_201_CREATED)

    def _run(self, func, *args):
        try:
            appt = self.get_object()  # 404 for missing or out-of-scope records
            scope = staff_scope(self.request, "emr.write", own_practitioner=True) if self.action in (
                "start_consultation", "complete") else staff_scope(self.request)
            appt = func(appt.id, *args, scope=scope)
        except (PermissionDenied, NotFound):
            self._audit_denial(self.action, self.kwargs.get("pk", ""))
            raise
        except services.BookingError as error:
            self._audit_denial(self.action, self.kwargs.get("pk", ""))
            return refused(error)
        return Response(self.get_serializer(appt).data)

    # --- desk actions (front office: appointments.write) ---

    @extend_schema(request=None, responses=AppointmentSerializer)
    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        """Staff cannot confirm payment-required holds without payment evidence."""
        record_security_event(request=request, actor=request.user, facility=facility_for_request(request),
            action="appointment.confirm", result="failure", resource_type="appointment", resource_id=pk)
        raise PermissionDenied("Manual payment confirmation is unavailable.")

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
            services.reschedule,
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
        """Mark a booked visit after the session end and configured grace period."""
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
