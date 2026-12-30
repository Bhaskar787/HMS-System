from django.contrib import admin

from apps.core.admin_security import FacilityScopedReadOnlyAdmin

from .models import ClinicalNote, Diagnosis, Encounter, NoteAddendum, Prescription, Vitals
from .authorization import clinical_encounters


class ClinicalReadOnlyAdmin(FacilityScopedReadOnlyAdmin):
    """The admin uses exactly the same clinical scope as the API."""
    encounter_lookup = "encounter_id"

    def get_queryset(self, request):
        rows = super().get_queryset(request)
        _, encounters = clinical_encounters(request)
        return rows.filter(**{self.encounter_lookup + "__in": encounters.values("pk")})

    def has_view_permission(self, request, obj=None):
        if not super().has_view_permission(request, obj):
            return False
        if obj is None:
            return True
        _, encounters = clinical_encounters(request)
        return self.model.objects.filter(pk=obj.pk, **{
            self.encounter_lookup + "__in": encounters.values("pk")
        }).exists()

@admin.register(Encounter)
class EncounterAdmin(ClinicalReadOnlyAdmin):
    encounter_lookup = "pk"
    """Read-only, like every admin page: encounters change only through apps.emr.services."""

    required_hms_permission = "emr.read"
    list_display = ("number", "status", "patient", "practitioner", "department", "opened_at", "closed_at")
    list_filter = ("status", "encounter_type")
    search_fields = ("number", "patient__uhid")
    ordering = ("-opened_at",)

@admin.register(Vitals)
class VitalsAdmin(ClinicalReadOnlyAdmin):
    """Read-only: vitals are append-only and recorded through apps.emr.services."""

    required_hms_permission = "emr.read"
    facility_lookup = "encounter__facility"
    list_display = ("encounter", "taken_at", "bp_systolic", "bp_diastolic", "pulse", "temperature_c", "spo2", "created_by")
    search_fields = ("encounter__number",)
    ordering = ("-taken_at",)

@admin.register(ClinicalNote)
class ClinicalNoteAdmin(ClinicalReadOnlyAdmin):
    """Read-only: notes are written and signed through apps.emr.services."""

    required_hms_permission = "emr.read"
    facility_lookup = "encounter__facility"
    list_display = ("encounter", "author", "status", "version", "signed_at")
    list_filter = ("status",)
    search_fields = ("encounter__number",)


@admin.register(NoteAddendum)
class NoteAddendumAdmin(ClinicalReadOnlyAdmin):
    encounter_lookup = "note__encounter_id"
    required_hms_permission = "emr.read"
    facility_lookup = "note__encounter__facility"
    list_display = ("note", "author", "created_at")
    search_fields = ("note__encounter__number",)

@admin.register(Prescription)
class PrescriptionAdmin(ClinicalReadOnlyAdmin):
    """Read-only: prescriptions are issued and cancelled through apps.emr.services."""

    required_hms_permission = "emr.read"
    facility_lookup = "encounter__facility"
    list_display = ("pk", "encounter", "prescriber", "status", "issued_at")
    list_filter = ("status",)
    search_fields = ("encounter__number",)

@admin.register(Diagnosis)
class DiagnosisAdmin(ClinicalReadOnlyAdmin):
    """Read-only: diagnoses are added and removed through apps.emr.services."""

    required_hms_permission = "emr.read"
    facility_lookup = "encounter__facility"
    list_display = ("encounter", "code_value", "code_title", "text", "is_primary", "status")
    list_filter = ("status", "is_primary")
    search_fields = ("encounter__number", "code_value")
