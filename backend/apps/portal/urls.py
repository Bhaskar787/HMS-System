from django.urls import path

from . import lab_report_views, otp_views, views, lifecycle_views

urlpatterns = [
    path("lab-reports/", lab_report_views.PortalLabReportsView.as_view(), name="portal-lab-reports"),
    path("lab-reports/<uuid:version_id>/", lab_report_views.PortalLabReportDetailView.as_view(), name="portal-lab-report"),
    path("lab-reports/<uuid:version_id>/pdf/", lab_report_views.PortalLabReportPdfView.as_view(), name="portal-lab-report-pdf"),
    path("patients/<uuid:patient_id>/account-status/", lifecycle_views.account_status, name="portal-account-status"),
    path("accounts/<int:pk>/lifecycle/<str:action>/", lifecycle_views.account_lifecycle, name="portal-account-lifecycle"),
    path("patients/<uuid:patient_id>/consents/", lifecycle_views.consent_history, name="portal-consent-history"),
    path("consents/<int:pk>/withdraw/", lifecycle_views.consent_withdraw, name="portal-consent-withdraw"),
    path("capabilities/", views.capabilities, name="portal-capabilities"),
    path("register/", otp_views.register, name="portal-register"),
    path("link/", otp_views.link, name="portal-link"),
    path("login/", otp_views.login, name="portal-login"),
    path("otp/verify/", otp_views.verify, name="portal-otp-verify"),
    path("recovery/<uuid:patient_id>/", otp_views.recovery, name="portal-recovery"),
    path("me/", views.me, name="portal-me"),
    path("doctors/", views.doctors, name="portal-doctors"),
    path("slots/free/", views.free_slots, name="portal-free-slots"),
    path("appointments/", views.my_appointments, name="portal-appointments"),
    path("appointments/<int:appointment_id>/", views.my_appointment, name="portal-appointment"),
    path("appointments/<int:appointment_id>/cancel/", views.cancel_my_appointment, name="portal-appointment-cancel"),
    path("appointments/<int:appointment_id>/pay/", views.pay_my_appointment, name="portal-appointment-pay"),
]