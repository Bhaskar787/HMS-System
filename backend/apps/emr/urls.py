from rest_framework.routers import DefaultRouter

from .views import EncounterViewSet

router = DefaultRouter()
router.register("encounters", EncounterViewSet, basename="emr-encounter")

urlpatterns = [*router.urls]