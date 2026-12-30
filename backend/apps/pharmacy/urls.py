from django.urls import path

from . import views

urlpatterns = [
    path("stores/", views.stores, name="pharmacy-stores"),
    path("catalogue/", views.catalogue, name="pharmacy-catalogue"),
    path("expiry-alerts/", views.expiry_alerts, name="pharmacy-expiry-alerts"),
    path("prescriptions/", views.prescriptions, name="pharmacy-prescriptions"),
    path("prescriptions/<int:prescription_id>/", views.prescription_detail, name="pharmacy-prescription"),
    path("prescriptions/<int:prescription_id>/check/", views.prescription_check, name="pharmacy-check"),
    path("prescriptions/<int:prescription_id>/dispense/", views.prescription_dispense, name="pharmacy-dispense"),
    path("prescriptions/<int:prescription_id>/close/", views.prescription_close, name="pharmacy-close"),
    path("dispense-lines/<uuid:line_id>/returns/", views.dispense_line_return, name="pharmacy-return"),
    path("allergies/", views.allergies, name="pharmacy-allergies"),
    path("allergies/<uuid:allergy_id>/retire/", views.allergy_retire, name="pharmacy-allergy-retire"),
    path("safety-rules/", views.safety_rules, name="pharmacy-safety-rules"),
    path("safety-rules/<str:kind>/", views.safety_rule_add, name="pharmacy-safety-rule-add"),
    path("safety-rules/<str:kind>/<uuid:rule_id>/retire/", views.safety_rule_retire, name="pharmacy-safety-rule-retire"),
]
