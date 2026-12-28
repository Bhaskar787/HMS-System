from rest_framework.routers import DefaultRouter

from .views import DiagnosisCodeViewSet, EncounterViewSet

router = DefaultRouter()
router.register("encounters", EncounterViewSet, basename="emr-encounter")
router.register("diagnosis-codes", DiagnosisCodeViewSet, basename="emr-diagnosis-code")

urlpatterns = [*router.urls]