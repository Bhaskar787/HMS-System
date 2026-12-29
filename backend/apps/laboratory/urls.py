from django.urls import path

from . import views

urlpatterns = [
    path("", views.CatalogueListView.as_view(), name="lab-catalogue-list"),
    path("readiness/", views.ReadinessView.as_view(), name="lab-catalogue-readiness"),
    path("categories/", views.CategoryView.as_view(), name="lab-catalogue-categories"),
    path("categories/<uuid:row_id>/", views.CategoryEditView.as_view(), name="lab-catalogue-category-edit"),
    path("units/", views.UnitView.as_view(), name="lab-catalogue-units"),
    path("units/<uuid:row_id>/", views.UnitEditView.as_view(), name="lab-catalogue-unit-edit"),
    path("tests/", views.TestCreateView.as_view(), name="lab-catalogue-test-create"),
    path("tests/<uuid:test_id>/versions/", views.TestVersionsView.as_view(), name="lab-catalogue-test-versions"),
    path("versions/<uuid:version_id>/", views.VersionView.as_view(), name="lab-catalogue-version"),
    path("versions/<uuid:version_id>/publish/", views.PublishView.as_view(), name="lab-catalogue-publish"),
    path("versions/<uuid:version_id>/retire/", views.RetireView.as_view(), name="lab-catalogue-retire"),
]
