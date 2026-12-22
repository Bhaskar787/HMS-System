from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import NextWalkInSessionView, WalkInTicketViewSet

router = DefaultRouter()
router.register("walk-in/tickets", WalkInTicketViewSet, basename="walk-in-ticket")

urlpatterns = [
    path("walk-in/next-session/", NextWalkInSessionView.as_view(), name="walk-in-next-session"),
    *router.urls,
]