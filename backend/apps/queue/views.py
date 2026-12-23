"""Walk-in queue API (desk side). Views only translate HTTP to and from services.py."""

from django.db.models import Q
from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import mixins, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.audit import record_security_event
from apps.identity.access import department_for_request, facility_for_request
from apps.identity.permissions import require_module, require_permission
from apps.identity.selectors import practitioner_for_user
from apps.patients.selectors import visible_patient_queryset

from . import services
from .models import WalkInTicket
from .serializers import (
    CancelTicketSerializer,
    DoctorQueueSerializer,
    DoctorQueueTicketSerializer,
    IssueTicketSerializer,
    NextSessionQuerySerializer,
    NextSessionSerializer,
    TicketListQuerySerializer,
    TicketPrintSerializer,
    WalkInTicketSerializer,
)

# The "queue" module must be on for the facility; Front office has queue.write,
# doctors and nurses queue.read.
CAN_READ = [require_module("queue"), require_permission("queue.read")]
CAN_WRITE = [require_module("queue"), require_permission("queue.write")]


def no_facility():
    return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)


def refused(error):
    """A queue rule said no: 409 Conflict with the reason."""
    return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)


class NextWalkInSessionView(APIView):
    permission_classes = CAN_READ

    @extend_schema(parameters=[NextSessionQuerySerializer], responses=NextSessionSerializer)
    def get(self, request):
        """The doctor's next walk-in session that can take a ticket, and tickets left."""
        query = NextSessionQuerySerializer(data=request.query_params)
        query.is_valid(raise_exception=True)
        facility = facility_for_request(request)
        if facility is None:
            return no_facility()
        now = timezone.localtime()
        opening = services.next_walk_in_session(query.validated_data["practitioner_id"], facility.pk, now=now)
        if opening is None:
            return Response(
                {"detail": f"No walk-in session with tickets left in the next {services.LOOKAHEAD_DAYS} days."},
                status=status.HTTP_404_NOT_FOUND,
            )
        return Response(NextSessionSerializer(opening, context={"now": now}).data)


class WalkInTicketViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Desk work on walk-in tickets: issue, day list, check in, cancel, print."""

    serializer_class = WalkInTicketSerializer
    pagination_class = None          # one doctor's day is a short list (capacity caps it)

    def get_permissions(self):
        rules = CAN_READ if self.action in ("list", "retrieve", "print_data") else CAN_WRITE
        return [rule() for rule in rules]

    def get_queryset(self):
        facility = facility_for_request(self.request)
        if facility is None:
            return WalkInTicket.objects.none()
        # Same privacy boundary as patient search: no restricted, merged or other-facility patients.
        qs = WalkInTicket.objects.filter(
            facility=facility, patient__in=visible_patient_queryset(facility)
        ).select_related("facility", "department", "practitioner__staff", "patient", "created_by")
        department = department_for_request(self.request)
        if department is not None:
            qs = qs.filter(department=department)
        return qs

    def filter_queryset(self, queryset):
        if self.action != "list":
            return queryset
        query = TicketListQuerySerializer(data=self.request.query_params)
        query.is_valid(raise_exception=True)
        params = query.validated_data
        queryset = queryset.filter(session_date=params.get("date") or timezone.localdate())
        if params.get("practitioner_id"):
            queryset = queryset.filter(practitioner_id=params["practitioner_id"])
        if params.get("status"):
            queryset = queryset.filter(status=params["status"])
        text = (params.get("patient_q") or "").strip()
        if text:
            queryset = queryset.filter(Q(patient__name__icontains=text) | Q(patient__uhid__icontains=text))
        return queryset.order_by("practitioner_id", "session_start_at", "token_number")

    def _audit(self, ticket, what):
        record_security_event(
            request=self.request, actor=self.request.user, facility=ticket.facility,
            action=f"walk_in.{what}", result="success", resource_type="walk_in_ticket",
            resource_id=ticket.pk, metadata={"status": ticket.status, "token": ticket.token},
        )

    @extend_schema(parameters=[TicketListQuerySerializer], responses=WalkInTicketSerializer(many=True))
    def list(self, request, *args, **kwargs):
        """Tickets for one day (default today), optionally for one doctor, status or patient."""
        return super().list(request, *args, **kwargs)

    @extend_schema(request=IssueTicketSerializer, responses={201: WalkInTicketSerializer})
    def create(self, request):
        """Issue the next walk-in token for a patient (fee paid at the counter)."""
        body = IssueTicketSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        facility = facility_for_request(request)
        if facility is None:
            return no_facility()
        try:
            ticket = services.issue_ticket(facility=facility, issued_by=request.user, **body.validated_data)
        except services.QueueError as error:
            return refused(error)
        self._audit(ticket, "issued")
        return Response(WalkInTicketSerializer(ticket).data, status=status.HTTP_201_CREATED)

    def _run(self, func, what, *args):
        ticket = self.get_object()                     # 404 if not visible at this facility
        try:
            ticket = func(ticket.pk, *args)
        except services.QueueError as error:
            return refused(error)
        self._audit(ticket, what)
        return Response(WalkInTicketSerializer(ticket).data)

    @extend_schema(request=None, responses=WalkInTicketSerializer)
    @action(detail=True, methods=["post"], url_path="check-in")
    def check_in(self, request, pk=None):
        """Patient has arrived on the ticket's day (issued -> waiting)."""
        return self._run(services.check_in, "checked_in")

    @extend_schema(request=CancelTicketSerializer, responses=WalkInTicketSerializer)
    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        """Cancel an issued or waiting ticket; its place opens up again."""
        body = CancelTicketSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        return self._run(services.cancel, "cancelled", body.validated_data["reason"])

    @extend_schema(request=None, responses=TicketPrintSerializer)
    @action(detail=True, methods=["get"], url_path="print")
    def print_data(self, request, pk=None):
        """What the printed ticket shows. Only issued or waiting tickets can be printed."""
        ticket = self.get_object()
        try:
            services.ticket_for_print(ticket)
        except services.QueueError as error:
            return refused(error)
        return Response(TicketPrintSerializer(ticket).data)


# --- doctor's queue ---
# Doctors only (emr.write, like starting an appointment consultation), and always
# their own queue: the practitioner comes from the login, never from the request.
CAN_TREAT = [require_module("queue"), require_permission("emr.write")]


class DoctorQueueMixin:
    permission_classes = CAN_TREAT

    def doctor(self, request):
        """(facility, practitioner) for the signed-in doctor, or an error Response."""
        facility = facility_for_request(request)
        if facility is None:
            return None, None, no_facility()
        practitioner = practitioner_for_user(request.user, facility)
        if practitioner is None:
            return None, None, Response(
                {"detail": "Only a doctor with a practitioner profile at this facility has a queue."},
                status=status.HTTP_403_FORBIDDEN,
            )
        return facility, practitioner, None

    def audit(self, request, ticket, what):
        record_security_event(
            request=request, actor=request.user, facility=ticket.facility,
            action=f"walk_in.{what}", result="success", resource_type="walk_in_ticket",
            resource_id=ticket.pk, metadata={"status": ticket.status, "token": ticket.token},
        )


class DoctorQueueView(DoctorQueueMixin, APIView):
    @extend_schema(responses=DoctorQueueSerializer)
    def get(self, request):
        """Today's walk-in queue of the signed-in doctor: now serving, waiting (calling order), counts."""
        facility, practitioner, error = self.doctor(request)
        if error:
            return error
        queue = services.doctor_queue(practitioner.pk, facility)
        counts = queue["counts"]
        return Response(DoctorQueueSerializer({
            "doctor_name": practitioner.staff.full_name, "date": queue["date"],
            "now_serving": queue["now_serving"], "waiting": queue["waiting"],
            "not_arrived": counts["issued"], "completed": counts["completed"],
            "cancelled": counts["cancelled"], "no_show": counts["no_show"],
        }).data)


class DoctorCallNextView(DoctorQueueMixin, APIView):
    @extend_schema(request=None, responses=DoctorQueueTicketSerializer)
    def post(self, request):
        """Call the next arrived patient (priority first, then token order)."""
        facility, practitioner, error = self.doctor(request)
        if error:
            return error
        try:
            ticket = services.call_next(practitioner.pk, facility)
        except services.QueueError as problem:
            return refused(problem)
        self.audit(request, ticket, "called")
        return Response(DoctorQueueTicketSerializer(ticket).data)


class DoctorTicketActionView(DoctorQueueMixin, APIView):
    """start / complete / send-back on one ticket in the doctor's own queue."""

    ACTIONS = {
        "start": (services.start_consultation, "consultation_started"),
        "complete": (services.complete, "completed"),
        "send-back": (services.send_back, "sent_back"),
    }

    @extend_schema(request=None, responses=DoctorQueueTicketSerializer)
    def post(self, request, ticket_id, action_name):
        facility, practitioner, error = self.doctor(request)
        if error:
            return error
        if action_name not in self.ACTIONS:
            return Response({"detail": "Unknown action."}, status=status.HTTP_404_NOT_FOUND)
        visible = services.doctor_day_tickets(practitioner.pk, facility, timezone.localdate())
        if not visible.filter(pk=ticket_id).exists():
            return Response({"detail": "Not found."}, status=status.HTTP_404_NOT_FOUND)
        func, what = self.ACTIONS[action_name]
        try:
            ticket = func(ticket_id, practitioner.pk)
        except services.QueueError as problem:
            return refused(problem)
        self.audit(request, ticket, what)
        return Response(DoctorQueueTicketSerializer(ticket).data)