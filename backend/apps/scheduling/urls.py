from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import AppointmentViewSet, FreeSlotsView, FreeSlotRangeView, SchedulingDepartmentsView, SchedulingPractitionersView

router = DefaultRouter()
router.register("appointments", AppointmentViewSet, basename="appointment")

urlpatterns = [
    path("departments/", SchedulingDepartmentsView.as_view(), name="scheduling-departments"),
    path("practitioners/", SchedulingPractitionersView.as_view(), name="scheduling-practitioners"),
    path("slots/free-range/", FreeSlotRangeView.as_view(), name="free-slot-range"),
    path("slots/free/", FreeSlotsView.as_view(), name="free-slots"),
    *router.urls,
]
