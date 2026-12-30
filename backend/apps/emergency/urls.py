from django.urls import path

from . import views

urlpatterns = [
    path("settings/", views.SettingsView.as_view(), name="emergency-settings"),
    path("beds/", views.BedListView.as_view(), name="emergency-beds"),
    path("beds/<uuid:bed_id>/", views.BedView.as_view(), name="emergency-bed"),
    path("board/", views.BoardView.as_view(), name="emergency-board"),
    path("visits/", views.VisitListView.as_view(), name="emergency-visits"),
    path("visits/<uuid:visit_id>/", views.VisitView.as_view(), name="emergency-visit"),
    path("visits/<uuid:visit_id>/cancel/", views.VisitCancelView.as_view(), name="emergency-visit-cancel"),
    path("visits/<uuid:visit_id>/triage/", views.TriageView.as_view(), name="emergency-triage"),
    path("visits/<uuid:visit_id>/vitals/", views.VitalsView.as_view(), name="emergency-vitals"),
    path("visits/<uuid:visit_id>/doctor/", views.DoctorView.as_view(), name="emergency-doctor"),
    path("visits/<uuid:visit_id>/bed/", views.VisitBedView.as_view(), name="emergency-visit-bed"),
    path("visits/<uuid:visit_id>/disposition/", views.DispositionView.as_view(), name="emergency-disposition"),
    path("visits/<uuid:visit_id>/mlc/", views.MedicoLegalView.as_view(), name="emergency-mlc"),
    path("visits/<uuid:visit_id>/mlc/lock/", views.MedicoLegalLockView.as_view(), name="emergency-mlc-lock"),
    path("visits/<uuid:visit_id>/mlc/addenda/", views.MedicoLegalAddendumView.as_view(), name="emergency-mlc-addenda"),
    path("admission-requests/", views.AdmissionRequestListView.as_view(), name="emergency-admission-requests"),
    path("admission-requests/<uuid:request_id>/cancel/", views.AdmissionRequestCancelView.as_view(),
         name="emergency-admission-request-cancel"),
]
