from django.contrib import admin

from .models import PatientAccount


@admin.register(PatientAccount)
class PatientAccountAdmin(admin.ModelAdmin):
    list_display = ("phone", "email", "patient", "is_verified", "is_active", "created_at")
    list_filter = ("is_verified", "is_active")
    search_fields = ("phone", "email", "patient__uhid")
    raw_id_fields = ("user", "patient")
    readonly_fields = ("consent_at", "created_at", "updated_at")