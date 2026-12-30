from rest_framework.routers import DefaultRouter

from .views import DiagnosisCodeViewSet, EncounterViewSet

router = DefaultRouter(use_regex_path=False)
router.register("encounters", EncounterViewSet, basename="emr-encounter")
router.register("diagnosis-codes", DiagnosisCodeViewSet, basename="emr-diagnosis-code")

urlpatterns = [*router.urls]