"""Walk-in queue API (desk side)."""

from django.utils import timezone
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.identity.access import facility_for_request
from apps.identity.permissions import require_module, require_permission

from . import services
from .serializers import (
    IssueTicketSerializer,
    NextSessionQuerySerializer,
    NextSessionSerializer,
    WalkInTicketSerializer,
)

# The "queue" module must be on for the facility; Front office has queue.write,
# doctors and nurses queue.read.
CAN_READ = [require_module("queue"), require_permission("queue.read")]
CAN_ISSUE = [require_module("queue"), require_permission("queue.write")]


def no_facility():
    return Response({"detail": "Select a valid facility."}, status=status.HTTP_403_FORBIDDEN)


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


class IssueWalkInTicketView(APIView):
    permission_classes = CAN_ISSUE

    @extend_schema(request=IssueTicketSerializer, responses={201: WalkInTicketSerializer})
    def post(self, request):
        """Issue the next walk-in token for a patient (fee paid at the counter)."""
        body = IssueTicketSerializer(data=request.data)
        body.is_valid(raise_exception=True)
        facility = facility_for_request(request)
        if facility is None:
            return no_facility()
        try:
            ticket = services.issue_ticket(facility=facility, issued_by=request.user, **body.validated_data)
        except services.QueueError as error:
            return Response({"detail": str(error)}, status=status.HTTP_409_CONFLICT)
        return Response(WalkInTicketSerializer(ticket).data, status=status.HTTP_201_CREATED)