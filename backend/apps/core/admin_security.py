"""Shared facility-aware, read-only controls for Django admin diagnostics."""

from django.contrib import admin
from django.core.exceptions import PermissionDenied

from apps.identity.access import (
    department_for_request,
    department_scope_is_valid,
    facility_for_request,
    user_has_permission,
)


class SystemDiagnosticAdminMixin:
    """Global diagnostics require an active system superuser and model view permission."""

    def has_module_permission(self, request):
        return bool(request.user.is_active and request.user.is_superuser
                    and super().has_module_permission(request))

    def has_view_permission(self, request, obj=None):
        permission = f"{self.model._meta.app_label}.view_{self.model._meta.model_name}"
        return bool(request.user.is_active and request.user.is_superuser
                    and request.user.has_perm(permission))

    def history_view(self, request, object_id, extra_context=None):
        raise PermissionDenied


class FacilityScopedReadOnlyAdmin(admin.ModelAdmin):
    """Read-only diagnostics gated by the existing HMS RBAC and facility scope."""

    required_hms_permission = "admin.read"
    facility_lookup = "facility"
    department_lookup = None
    actions = None
    inlines = ()
    autocomplete_fields = ()
    raw_id_fields = ()

    def authorized_scope(self, request):
        if not department_scope_is_valid(request):
            return None
        facility = facility_for_request(request)
        if facility is None:
            return None
        department = department_for_request(request)
        if not user_has_permission(
            request.user,
            self.required_hms_permission,
            facility=facility,
            department=department,
        ):
            return None
        return facility, department

    def has_module_permission(self, request):
        return (
            super().has_module_permission(request)
            and self.authorized_scope(request) is not None
        )

    def has_view_permission(self, request, obj=None):
        return (
            super().has_view_permission(request, obj)
            and self.authorized_scope(request) is not None
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        scope = self.authorized_scope(request)
        if scope is None:
            return queryset.none()

        facility, department = scope
        if self.facility_lookup:
            value = facility.pk if self.facility_lookup == "pk" else facility
            queryset = queryset.filter(**{self.facility_lookup: value})
        if department is not None and self.department_lookup:
            value = department.pk if self.department_lookup == "pk" else department
            queryset = queryset.filter(**{self.department_lookup: value})
        return queryset
