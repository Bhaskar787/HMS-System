from django.urls import path
from rest_framework.routers import DefaultRouter

from .views import AppointmentViewSet, FreeSlotsView, FreeSlotRangeView, SchedulingDepartmentsView, SchedulingPractitionersView
from .lifecycle_views import managed_slots, schedule_lifecycle, slot_lifecycle

router = DefaultRouter()
router.register("appointments", AppointmentViewSet, basename="appointment")

urlpatterns = [
    path("schedules/<int:pk>/lifecycle/<str:action>/", schedule_lifecycle, name="schedule-lifecycle"),
    path("schedules/<int:pk>/slots/", managed_slots, name="managed-schedule-slots"),
    path("slots/<int:pk>/lifecycle/<str:action>/", slot_lifecycle, name="slot-lifecycle"),
    path("departments/", SchedulingDepartmentsView.as_view(), name="scheduling-departments"),
    path("practitioners/", SchedulingPractitionersView.as_view(), name="scheduling-practitioners"),
    path("slots/free-range/", FreeSlotRangeView.as_view(), name="free-slot-range"),
    path("slots/free/", FreeSlotsView.as_view(), name="free-slots"),
    *router.urls,
]
