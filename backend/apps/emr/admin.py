from django.contrib import admin

from apps.core.admin_security import FacilityScopedReadOnlyAdmin

from .models import ClinicalNote, Diagnosis, Encounter, NoteAddendum, Prescription, Vitals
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
    
@admin.register(ClinicalNote)
class ClinicalNoteAdmin(FacilityScopedReadOnlyAdmin):
    """Read-only: notes are written and signed through apps.emr.services."""

    required_hms_permission = "emr.read"
    facility_lookup = "encounter__facility"
    list_display = ("encounter", "author", "status", "version", "signed_at")
    list_filter = ("status",)
    search_fields = ("encounter__number",)


@admin.register(NoteAddendum)
class NoteAddendumAdmin(FacilityScopedReadOnlyAdmin):
    required_hms_permission = "emr.read"
    facility_lookup = "note__encounter__facility"
    list_display = ("note", "author", "created_at")
    search_fields = ("note__encounter__number",)    
    
@admin.register(Prescription)
class PrescriptionAdmin(FacilityScopedReadOnlyAdmin):
    """Read-only: prescriptions are issued and cancelled through apps.emr.services."""

    required_hms_permission = "emr.read"
    facility_lookup = "encounter__facility"
    list_display = ("pk", "encounter", "prescriber", "status", "issued_at")
    list_filter = ("status",)
    search_fields = ("encounter__number",)    
    
@admin.register(Diagnosis)
class DiagnosisAdmin(FacilityScopedReadOnlyAdmin):
    """Read-only: diagnoses are added and removed through apps.emr.services."""

    required_hms_permission = "emr.read"
    facility_lookup = "encounter__facility"
    list_display = ("encounter", "code_value", "code_title", "text", "is_primary", "status")
    list_filter = ("status", "is_primary")
    search_fields = ("encounter__number", "code_value")    
    
    
    
    
    