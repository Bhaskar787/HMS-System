from django.urls import path

from . import views as v

urlpatterns = [
    path("census/", v.CensusReportView.as_view(), name="reports-census"),
    path("collections/", v.CollectionsReportView.as_view(), name="reports-collections"),
    path("unbilled/", v.UnbilledReportView.as_view(), name="reports-unbilled"),
    path("diagnostics/", v.DiagnosticsReportView.as_view(), name="reports-diagnostics"),
    path("stock-alerts/", v.StockAlertsReportView.as_view(), name="reports-stock-alerts"),
    path("hmis/config/", v.HmisConfigView.as_view(), name="reports-hmis-config"),
    path("hmis/mappings/", v.HmisMappingListView.as_view(), name="reports-hmis-mappings"),
    path("hmis/mappings/<uuid:pk>/", v.HmisMappingDetailView.as_view(), name="reports-hmis-mapping-detail"),
    path("hmis/exports/", v.HmisExportListView.as_view(), name="reports-hmis-exports"),
    path("hmis/exports/<uuid:pk>/", v.HmisExportDetailView.as_view(), name="reports-hmis-export-detail"),
    path("hmis/exports/<uuid:pk>/download/", v.HmisExportDownloadView.as_view(), name="reports-hmis-export-download"),
    path("custom-builder/catalog/", v.CustomBuilderCatalogView.as_view(), name="reports-builder-catalog"),
    path("custom-builder/run/", v.CustomBuilderRunView.as_view(), name="reports-builder-run"),
    path("custom-builder/templates/", v.SavedReportTemplateListView.as_view(), name="reports-builder-templates"),
    path("custom-builder/templates/<uuid:pk>/", v.SavedReportTemplateDetailView.as_view(), name="reports-builder-template-detail"),
    path("digests/", v.ReportDigestListView.as_view(), name="reports-digests"),
    path("digests/runs/", v.ReportDigestRunListView.as_view(), name="reports-digest-runs"),
    path("digests/<uuid:pk>/", v.ReportDigestDetailView.as_view(), name="reports-digest-detail"),
    path("digests/<uuid:pk>/send-now/", v.ReportDigestSendNowView.as_view(), name="reports-digest-send-now"),
]
