from django.contrib import admin

from apps.core.admin_security import FacilityScopedReadOnlyAdmin

from .models import Encounter


@admin.register(Encounter)
class EncounterAdmin(FacilityScopedReadOnlyAdmin):
    """Read-only, like every admin page: encounters change only through apps.emr.services."""

    required_hms_permission = "emr.read"
    list_display = ("number", "status", "patient", "practitioner", "department", "opened_at", "closed_at")
    list_filter = ("status", "encounter_type")
    search_fields = ("number", "patient__uhid")
    ordering = ("-opened_at",)