from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import AppointmentViewSet, FreeSlotsView

router = DefaultRouter()
router.register("appointments", AppointmentViewSet, basename="appointment")

urlpatterns = [
    path("slots/free/", FreeSlotsView.as_view(), name="free-slots"),
    *router.urls,
]