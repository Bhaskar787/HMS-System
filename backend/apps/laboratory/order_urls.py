from django.urls import path

from . import order_views, clinical_workspace

urlpatterns = [
    path("encounters/<int:encounter_id>/catalogue/", clinical_workspace.ClinicalCatalogueView.as_view(), name="lab-clinical-catalogue"),
    path("encounters/<int:encounter_id>/reports/", clinical_workspace.ClinicalReportsView.as_view(), name="lab-clinical-reports"),
    path("encounters/<int:encounter_id>/reports/<uuid:version_id>/pdf/", clinical_workspace.ClinicalReportPdfView.as_view(), name="lab-clinical-report-pdf"),
    path("", order_views.OrderCollectionView.as_view(), name="lab-orders"),
    path("orderable-tests/", order_views.OrderableTestsView.as_view(), name="lab-orderable-tests"),
    path("<uuid:order_id>/", order_views.OrderDetailView.as_view(), name="lab-order-detail"),
    path("<uuid:order_id>/request-cancellation/", order_views.CancellationRequestView.as_view(),
         name="lab-order-request-cancellation"),
    path("<uuid:order_id>/cancel/", order_views.EarlyCancellationView.as_view(), name="lab-order-cancel"),
]
