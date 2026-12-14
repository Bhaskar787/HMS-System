from django.contrib import admin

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

admin.site.register(Facility)
admin.site.register(Department)
admin.site.register(Province)
admin.site.register(District)
admin.site.register(LocalLevel)


@admin.register(Module)
class ModuleAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "domain", "phase", "always_on")
    list_filter = ("domain", "phase")


@admin.register(FacilityModule)
class FacilityModuleAdmin(admin.ModelAdmin):
    list_display = ("facility", "module", "is_enabled")
    list_filter = ("is_enabled", "module__domain", "facility")


@admin.register(NumberSeries)
class NumberSeriesAdmin(admin.ModelAdmin):
    """Counters are managed by code. Deleting or editing one would restart or
    skip numbering, so an existing series is read-only and cannot be deleted."""

    list_display = ("scope", "series_type", "fiscal_year", "current_value")

    def get_readonly_fields(self, request, obj=None):
        if obj is not None:
            return ("scope", "series_type", "fiscal_year", "current_value")
        return ("current_value",)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SecurityAuditEvent)
class SecurityAuditEventAdmin(admin.ModelAdmin):
    list_display = ("created_at", "actor", "facility", "action", "resource_type", "resource_id", "result")
    list_filter = ("action", "result", "facility")
    readonly_fields = tuple(field.name for field in SecurityAuditEvent._meta.fields)
    date_hierarchy = "created_at"

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
