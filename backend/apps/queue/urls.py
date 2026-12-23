from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import (
    DoctorCallNextView,
    DoctorQueueView,
    DoctorTicketActionView,
    NextWalkInSessionView,
    WalkInTicketViewSet,
)

router = DefaultRouter()
router.register("walk-in/tickets", WalkInTicketViewSet, basename="walk-in-ticket")

urlpatterns = [
    path("walk-in/next-session/", NextWalkInSessionView.as_view(), name="walk-in-next-session"),
    path("doctor/today/", DoctorQueueView.as_view(), name="doctor-queue-today"),
    path("doctor/call-next/", DoctorCallNextView.as_view(), name="doctor-queue-call-next"),
    path(
        "doctor/tickets/<int:ticket_id>/<str:action_name>/",
        DoctorTicketActionView.as_view(), name="doctor-queue-ticket-action",
    ),
    *router.urls,
]