from django.contrib import admin
from .models import DoctorSchedule

# Register your models here.
@admin.register(DoctorSchedule)
class DoctorScheduleAdmin(admin.ModelAdmin):
    list_display = ("practitioner_id", "weekday", "start_time", "end_time", "slot_minutes", "valid_from", "is_active")
    list_filter = ("weekday", "is_active")