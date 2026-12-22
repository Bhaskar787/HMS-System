from django.contrib import admin
from django.core.exceptions import PermissionDenied

from apps.core.admin_security import FacilityScopedReadOnlyAdmin
from apps.identity.access import user_has_permission
from apps.patients.selectors import visible_patient_queryset

from .models import PatientAccount


@admin.register(PatientAccount)
class PatientAccountAdmin(FacilityScopedReadOnlyAdmin):
    """Read-only account diagnostics for facility-wide portal administrators."""

    required_hms_permission = "portal.read"
    facility_lookup = "patient__registered_facility"
    fields = ("id", "is_verified", "is_active", "consent_at", "created_at", "updated_at")
    list_display = ("id", "is_verified", "is_active", "created_at")
    list_filter = ("is_verified", "is_active")
    search_fields = ()

    def authorized_scope(self, request):
        scope = super().authorized_scope(request)
        if scope is None:
            return None
        facility, _department = scope
        # Patient accounts have no department ownership. A department-specific
        # grant or an explicitly selected department cannot authorize this list.
        if request.headers.get("X-Department-Code") or request.GET.get("department"):
            return None
        if not all(
            user_has_permission(request.user, code, facility=facility, department=None)
            for code in ("admin.read", "portal.read", "registration.read")
        ):
            return None
        return facility, None

    def has_view_permission(self, request, obj=None):
        # Django normally also accepts change permission for viewing.
        return request.user.has_perm("portal.view_patientaccount") and super().has_view_permission(request, obj)

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        scope = self.authorized_scope(request)
        if scope is None:
            return queryset.none()
        return queryset.filter(patient__in=visible_patient_queryset(scope[0]))

    def lookup_allowed(self, lookup, value, request=None):
        # Django permits local-field lookups by default. Contact lookups would
        # otherwise allow probing hidden login identifiers through the list.
        return lookup in {"is_verified", "is_verified__exact", "is_active", "is_active__exact"}

    def history_view(self, request, object_id, extra_context=None):
        # Legacy Django log entries may contain the account's old string
        # representation. Portal account changes belong in the service audit.
        raise PermissionDenied
