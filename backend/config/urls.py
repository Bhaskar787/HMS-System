from django.contrib import admin
from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView
from rest_framework_simplejwt.views import TokenBlacklistView, TokenRefreshView

from apps.core.views import health_check
from apps.identity.rbac_views import check_permission, list_modules, role_matrix, toggle_module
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
from apps.patients.views import register_patient, search_patients
from apps.identity.views import LoginView, me

urlpatterns = [
    path("admin/", admin.site.urls),
    path("api/v1/health/", health_check),
    path("api/v1/auth/login/", LoginView.as_view(), name="auth-login"),
    path("api/v1/auth/refresh/", TokenRefreshView.as_view(), name="auth-refresh"),
    path("api/v1/auth/logout/", TokenBlacklistView.as_view(), name="auth-logout"),
    path("api/v1/auth/me/", me, name="auth-me"),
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
    path("api/v1/roles/<str:role_name>/permissions/", set_role_permissions, name="role-permissions-set"),
    path("api/v1/patients/", register_patient, name="patient-register"),
    path("api/v1/patients/search/", search_patients, name="patient-search"),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema")),
    path("api/v1/scheduling/", include("apps.scheduling.urls")),
    path("api/v1/portal/", include("apps.portal.urls")),
]
