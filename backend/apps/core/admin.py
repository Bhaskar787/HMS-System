from django.contrib import admin

from .models import Department, District, Facility, LocalLevel, NumberSeries, Province

admin.site.register(Facility)
admin.site.register(Department)
admin.site.register(Province)
admin.site.register(District)
admin.site.register(LocalLevel)


@admin.register(NumberSeries)
class NumberSeriesAdmin(admin.ModelAdmin):
    list_display = ("scope", "series_type", "fiscal_year", "current_value")
    readonly_fields = ("current_value",)
