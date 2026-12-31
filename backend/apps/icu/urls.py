from django.urls import path

from . import views as v

ONE = "admissions/<uuid:admission_id>/"

urlpatterns = [
    path("setup/", v.SetupView.as_view(), name="icu-setup"),
    path("units/", v.UnitListView.as_view(), name="icu-units"),
    path("units/<uuid:pk>/", v.UnitView.as_view(), name="icu-unit"),
    path("patients/", v.PatientsView.as_view(), name="icu-patients"),
    path(ONE + "flowsheet/", v.FlowsheetView.as_view(), name="icu-flowsheet"),
    path(ONE + "entries/", v.EntryView.as_view(), name="icu-entries"),
    path(ONE + "fluids/", v.IcuFluidView.as_view(), name="icu-fluids"),
    path(ONE + "sofa/", v.SofaView.as_view(), name="icu-sofa"),
]
