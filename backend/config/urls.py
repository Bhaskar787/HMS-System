from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from apps.identity.token_views import SessionLogoutView, SessionRefreshView

from apps.core.views import health_check
from apps.identity.rbac_views import check_permission, list_modules, role_matrix, toggle_module
from apps.identity.audit_workspace import permission_history, security_events
from apps.identity.role_admin_views import (
    create_role_assignment,
    list_departments,
    list_role_assignments,
    list_roles,
    list_permission_codes,
    list_role_permission_changes,
    list_security_events,
    list_staff,
    revoke_role_assignment,
    set_role_permissions,
)
from apps.patients.correction_views import correction_preview, correction_history
from apps.patients import merge_views, access_views
from apps.patients.views import patient_registration_options, patient_detail, register_patient, search_patients
from apps.identity.views import LoginView, me
from apps.identity.lifecycle_views import facility_lifecycle, department_lifecycle, staff_lifecycle
from apps.identity.onboarding_views import revoke_staff_sessions, change_password, create_department, create_staff_password_reset_link, facilities, resend_staff_setup_link, setup_password, staff_account_status, staff_accounts, update_staff_profile
from apps.identity.clinical_setup_views import clinical_departments, clinical_practitioners, clinical_schedules, my_clinical_sessions

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/health/", health_check),
    path("api/v1/auth/login/", LoginView.as_view(), name="auth-login"),
    path("api/v1/auth/refresh/", SessionRefreshView.as_view(), name="auth-refresh"),
    path("api/v1/auth/logout/", SessionLogoutView.as_view(), name="auth-logout"),
    path("api/v1/auth/me/", me, name="auth-me"),
    path("api/v1/auth/password/setup/", setup_password, name="auth-password-setup"),
    path("api/v1/auth/password/change/", change_password, name="auth-password-change"),
    path("api/v1/facilities/<int:facility_id>/lifecycle/<str:action>/", facility_lifecycle),
    path("api/v1/departments/<int:department_id>/lifecycle/<str:action>/", department_lifecycle),
    path("api/v1/staff/accounts/<str:staff_code>/lifecycle/<str:action>/", staff_lifecycle),
    path("api/v1/facilities/", facilities, name="facility-list-create"),
    path("api/v1/departments/create/", create_department, name="department-create"),
    path("api/v1/staff/accounts/", staff_accounts, name="staff-account-list-create"),
    path("api/v1/staff/accounts/<str:staff_code>/revoke-sessions/", revoke_staff_sessions, name="staff-session-revoke"),
    path("api/v1/staff/accounts/<str:staff_code>/status/", staff_account_status, name="staff-account-status"),
    path("api/v1/staff/accounts/<str:staff_code>/", update_staff_profile, name="staff-account-detail"),
    path("api/v1/staff/accounts/<str:staff_code>/setup-link/", resend_staff_setup_link, name="staff-account-setup-link"),
    path("api/v1/staff/accounts/<str:staff_code>/password-reset-link/", create_staff_password_reset_link, name="staff-account-password-reset-link"),
    path("api/v1/clinical-setup/departments/", clinical_departments, name="clinical-setup-departments"),
    path("api/v1/clinical-setup/practitioners/", clinical_practitioners, name="clinical-practitioner-setup"),
    path("api/v1/clinical-setup/schedules/", clinical_schedules, name="clinical-schedule-setup"),
    path("api/v1/clinical-setup/my-sessions/", my_clinical_sessions, name="my-clinical-sessions"),
    path("api/v1/modules/", list_modules, name="modules-list"),
    path("api/v1/modules/<slug:code>/", toggle_module, name="modules-toggle"),
    path("api/v1/rbac/matrix/", role_matrix, name="rbac-matrix"),
    path("api/v1/rbac/check/", check_permission, name="rbac-check"),
    path("api/v1/staff/", list_staff, name="staff-list"),
    path("api/v1/departments/", list_departments, name="departments-list"),
    path("api/v1/role-assignments/", list_role_assignments, name="role-assignment-list"),
    path("api/v1/role-assignments/create/", create_role_assignment, name="role-assignment-create"),
    path("api/v1/role-assignments/<int:assignment_id>/", revoke_role_assignment, name="role-assignment-revoke"),
    path("api/v1/roles/", list_roles, name="roles-list"),
    path("api/v1/permissions/", list_permission_codes, name="permission-codes-list"),
    path("api/v1/role-permission-changes/", list_role_permission_changes, name="role-permission-change-list"),
    path("api/v1/security-events/", list_security_events, name="security-event-list"),
    path("api/v1/rbac/workspace/history/", permission_history, name="rbac-workspace-history"),
    path("api/v1/rbac/workspace/security-events/", security_events, name="rbac-workspace-events"),
    path("api/v1/roles/<str:role_name>/permissions/", set_role_permissions, name="role-permissions-set"),
    path("api/v1/patient-access/departments/", access_views.access_departments),
    path("api/v1/patient-access/requests/", access_views.access_requests),
    path("api/v1/patient-access/requests/preview/", access_views.request_preview),
    path("api/v1/patient-access/requests/create/", access_views.request_create),
    path("api/v1/patient-access/requests/<uuid:row_id>/preview/", access_views.decision_preview),
    path("api/v1/patient-access/requests/<uuid:row_id>/decide/", access_views.decision_apply),
    path("api/v1/patient-access/grants/", access_views.access_grants),
    path("api/v1/patient-access/grants/<uuid:row_id>/preview/", access_views.revoke_preview),
    path("api/v1/patient-access/grants/<uuid:row_id>/revoke/", access_views.revoke_apply),
    path("api/v1/patients/", register_patient, name="patient-register"),
    path("api/v1/patients/registration-options/", patient_registration_options, name="patient-registration-options"),
    path("api/v1/patients/search/", search_patients, name="patient-search"),
    path("api/v1/patients/merge-requests/", merge_views.pending_merges),
    path("api/v1/patients/merge-history/lookup/", merge_views.historical_lookup),
    path("api/v1/patients/merge-requests/<uuid:request_id>/preview/", merge_views.approval_preview),
    path("api/v1/patients/merge-requests/<uuid:request_id>/approve/", merge_views.approve),
    path("api/v1/patients/<uuid:patient_id>/duplicates/", merge_views.duplicate_candidates),
    path("api/v1/patients/<uuid:patient_id>/merge-preview/", merge_views.merge_preview),
    path("api/v1/patients/<uuid:patient_id>/merge-requests/", merge_views.merge_request),
    path("api/v1/patients/<uuid:patient_id>/merge-history/", merge_views.merge_history),
    path("api/v1/patients/<uuid:patient_id>/correction-preview/", correction_preview, name="patient-correction-preview"),
    path("api/v1/patients/<uuid:patient_id>/corrections/", correction_history, name="patient-correction-history"),
    path("api/v1/patients/<uuid:patient_id>/", patient_detail, name="patient-detail"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema")),
    path("api/v1/scheduling/", include("apps.scheduling.urls")),
    path("api/v1/portal/", include("apps.portal.urls")),
    path("api/v1/queue/", include("apps.queue.urls")),
    path("api/v1/laboratory/catalogue/", include("apps.laboratory.urls")),
    path("api/v1/laboratory/orders/", include("apps.laboratory.order_urls")),
    path("api/v1/laboratory/", include("apps.laboratory.specimen_urls")),
    path("api/v1/laboratory/", include("apps.laboratory.result_urls")),
    path("api/v1/laboratory/", include("apps.laboratory.analyzer_urls")),
    path("api/v1/emr/", include("apps.emr.urls")),
]
