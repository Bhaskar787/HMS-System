from django.contrib import admin

from .admin_security import FacilityScopedReadOnlyAdmin
from apps.identity.access import user_has_permission
from .models import (
    Department,
    District,
    Facility,
    FacilityModule,
    LocalLevel,
    Module,
    NumberSeries,
    Province,
    SecurityAuditEvent,
)


@admin.register(Facility)
class FacilityAdmin(FacilityScopedReadOnlyAdmin):
    facility_lookup = "pk"
    list_display = ("code", "name", "group_code", "is_active")
    search_fields = ("code", "name", "group_code")
    list_filter = ("is_active",)


@admin.register(Department)
class DepartmentAdmin(FacilityScopedReadOnlyAdmin):
    department_lookup = "pk"
    list_display = ("code", "name", "facility", "is_clinical", "is_active")
    list_filter = ("is_active", "is_clinical")
    search_fields = ("code", "name")
    list_select_related = ("facility",)


class GeographicReferenceAdmin(FacilityScopedReadOnlyAdmin):
    """Geographic reference data is shared and only inspected through HMS access."""

    facility_lookup = None
    list_select_related = ()


@admin.register(Province)
class ProvinceAdmin(GeographicReferenceAdmin):
    list_display = ("name", "name_local")
    search_fields = ("name", "name_local")


@admin.register(District)
class DistrictAdmin(GeographicReferenceAdmin):
    list_display = ("name", "province")
    list_filter = ("province",)
    search_fields = ("name", "province__name")
    list_select_related = ("province",)


@admin.register(LocalLevel)
class LocalLevelAdmin(GeographicReferenceAdmin):
    list_display = ("name", "district", "kind", "ward_count")
    list_filter = ("kind", "district__province")
    search_fields = ("name", "name_local", "district__name")
    list_select_related = ("district", "district__province")


@admin.register(Module)
class ModuleAdmin(FacilityScopedReadOnlyAdmin):
    facility_lookup = None
    list_display = ("code", "name", "domain", "phase", "always_on", "sort_order")
    list_filter = ("domain", "phase", "always_on")
    search_fields = ("code", "name")

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        scope = self.authorized_scope(request)
        if scope is None:
            return queryset.none()
        facility, _department = scope
        return queryset.filter(facility_flags__facility=facility).distinct()


@admin.register(FacilityModule)
class FacilityModuleAdmin(FacilityScopedReadOnlyAdmin):
    list_display = ("facility", "module", "is_enabled", "updated_at")
    list_filter = ("is_enabled", "module__domain")
    search_fields = ("module__code", "module__name")
    list_select_related = ("facility", "module")


@admin.register(NumberSeries)
class NumberSeriesAdmin(FacilityScopedReadOnlyAdmin):
    """Counter rows are service-managed; Admin must not create or edit them."""

    required_hms_permission = "admin.read"
    facility_lookup = None
    list_display = ("scope", "series_type", "fiscal_year", "current_value", "updated_at")
    list_filter = ("series_type", "fiscal_year")
    search_fields = ("scope", "series_type")

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        scope = self.authorized_scope(request)
        if scope is None:
            return queryset.none()
        facility, _department = scope
        return queryset.filter(scope__in={facility.code, facility.group_code})


@admin.register(SecurityAuditEvent)
class SecurityAuditEventAdmin(FacilityScopedReadOnlyAdmin):
    """Expose facility-local audit facts without raw metadata or identifiers."""

    fields = ("created_at", "actor", "facility", "action", "resource_type", "result")
    list_display = ("created_at", "actor", "facility", "action", "resource_type", "result")
    list_filter = ("action", "result")
    search_fields = ("actor__username", "action", "resource_type")
    date_hierarchy = "created_at"
    list_select_related = ("actor", "facility")

    def authorized_scope(self, request):
        scope = super().authorized_scope(request)
        if scope is None:
            return None
        facility, _department = scope
        # Audit rows have no department key. Do not expose facility-wide
        # records to department-only grants or pretend to filter by department.
        if request.headers.get("X-Department-Code") or request.GET.get("department"):
            return None
        if not user_has_permission(request.user, "admin.read", facility=facility, department=None):
            return None
        return scope
