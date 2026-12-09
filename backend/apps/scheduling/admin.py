from django.contrib import admin
from .models import DoctorSchedule, Slot

# Register your models here.
@admin.register(DoctorSchedule)
class DoctorScheduleAdmin(admin.ModelAdmin):
    list_display = ("practitioner_id", "weekday", "start_time", "end_time", "slot_minutes", "valid_from", "is_active")
    list_filter = ("weekday", "is_active")
    
@admin.register(Slot)
class SlotAdmin(admin.ModelAdmin):
    list_display = ("start_at", "end_at", "practitioner_id", "is_blocked")
    list_filter = ("is_blocked",)
    date_hierarchy = "start_at"