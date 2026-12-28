from django.contrib import admin

from apps.core.admin_security import FacilityScopedReadOnlyAdmin

from .models import Encounter, Vitals

@admin.register(Encounter)
class EncounterAdmin(FacilityScopedReadOnlyAdmin):
    """Read-only, like every admin page: encounters change only through apps.emr.services."""

    required_hms_permission = "emr.read"
    list_display = ("number", "status", "patient", "practitioner", "department", "opened_at", "closed_at")
    list_filter = ("status", "encounter_type")
    search_fields = ("number", "patient__uhid")
    ordering = ("-opened_at",)
    
@admin.register(Vitals)
class VitalsAdmin(FacilityScopedReadOnlyAdmin):
    """Read-only: vitals are append-only and recorded through apps.emr.services."""

    required_hms_permission = "emr.read"
    facility_lookup = "encounter__facility"
    list_display = ("encounter", "taken_at", "bp_systolic", "bp_diastolic", "pulse", "temperature_c", "spo2", "created_by")
    search_fields = ("encounter__number",)
    ordering = ("-taken_at",)