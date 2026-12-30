from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    DisplayBoardViewSet,
    DoctorCallNextView,
    DoctorQueueView,
    DoctorTicketActionView,
    NextWalkInSessionView,
    PublicBoardView,
    PublicTicketStatusView,
    WalkInTicketViewSet,
    WalkInDiscoveryView,
    QueueSummaryView,
)

router = DefaultRouter()
router.register("walk-in/tickets", WalkInTicketViewSet, basename="walk-in-ticket")
router.register("boards", DisplayBoardViewSet, basename="display-board")

urlpatterns = [
    path("dashboard-summary/", QueueSummaryView.as_view(), name="queue-dashboard-summary"),
    path("walk-in/discovery/", WalkInDiscoveryView.as_view(), name="walk-in-discovery"),
    path("walk-in/next-session/", NextWalkInSessionView.as_view(), name="walk-in-next-session"),
    path("doctor/today/", DoctorQueueView.as_view(), name="doctor-queue-today"),
    path("doctor/call-next/", DoctorCallNextView.as_view(), name="doctor-queue-call-next"),
    path(
        "doctor/tickets/<int:ticket_id>/<str:action_name>/",
        DoctorTicketActionView.as_view(), name="doctor-queue-ticket-action",
    ),
    path("board/<str:code>/", PublicBoardView.as_view(), name="public-board"),
    path("ticket/<str:code>/", PublicTicketStatusView.as_view(), name="public-ticket-status"),
    *router.urls,
]
