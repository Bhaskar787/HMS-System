from django.contrib import admin

from .models import Department, District, Facility, LocalLevel, NumberSeries, Province

admin.site.register(Facility)
admin.site.register(Department)
admin.site.register(Province)
admin.site.register(District)
admin.site.register(LocalLevel)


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