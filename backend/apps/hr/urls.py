from django.urls import path

from . import views

urlpatterns = [
    path("staff/", views.HrStaffListView.as_view(), name="hr-staff"),
    path("credentials/", views.CredentialListView.as_view(), name="hr-credentials"),
    path("credentials/<uuid:credential_id>/verify/", views.CredentialVerifyView.as_view(), name="hr-credential-verify"),
    path("credentials/alerts/", views.CredentialAlertsView.as_view(), name="hr-credential-alerts"),
    path("privileges/", views.PrivilegeListView.as_view(), name="hr-privileges"),
    path("privileges/<uuid:privilege_id>/revoke/", views.PrivilegeRevokeView.as_view(), name="hr-privilege-revoke"),
    path("shifts/", views.ShiftTemplateListView.as_view(), name="hr-shifts"),
    path("rosters/", views.DutyRosterListView.as_view(), name="hr-rosters"),
    path("rosters/<uuid:roster_id>/cancel/", views.DutyRosterCancelView.as_view(), name="hr-roster-cancel"),
    path("attendance/", views.AttendanceLogListView.as_view(), name="hr-attendance"),
    path("payroll/config/", views.PayrollConfigView.as_view(), name="hr-payroll-config"),
    path("payroll/structures/", views.PayStructureListView.as_view(), name="hr-pay-structures"),
    path("payroll/runs/", views.PayRunListView.as_view(), name="hr-payruns"),
    path("payroll/runs/<uuid:payrun_id>/calculate/", views.PayRunCalculateView.as_view(), name="hr-payrun-calculate"),
    path("payroll/runs/<uuid:payrun_id>/approve/", views.PayRunApproveView.as_view(), name="hr-payrun-approve"),
    path("payroll/runs/<uuid:payrun_id>/finalise/", views.PayRunFinaliseView.as_view(), name="hr-payrun-finalise"),
    path("clearances/", views.ClearanceListView.as_view(), name="hr-clearances"),
    path("clearances/<uuid:clearance_id>/", views.ClearanceUpdateView.as_view(), name="hr-clearance-update"),
    path("clearances/<uuid:clearance_id>/complete/", views.ClearanceCompleteView.as_view(), name="hr-clearance-complete"),
]
