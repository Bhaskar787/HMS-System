from django.contrib import admin

from .models import (
    Consent,
    Patient,
    PatientAddress,
    PatientCategory,
    PatientContact,
    PatientIdentifier,
    PatientMerge,
    PatientRelationship,
)

admin.site.register(PatientCategory)
admin.site.register(PatientMerge)


class ContactInline(admin.TabularInline):
    model = PatientContact
    extra = 0


class AddressInline(admin.TabularInline):
    model = PatientAddress
    extra = 0


class RelationshipInline(admin.TabularInline):
    model = PatientRelationship
    extra = 0
    fk_name = "patient"


@admin.register(Patient)
class PatientAdmin(admin.ModelAdmin):
    list_display = ("uhid", "name", "sex", "dob", "status", "registered_facility")
    list_filter = ("status", "sex", "registered_facility")
    search_fields = ("uhid", "name", "name_local")
    readonly_fields = ("uhid", "name_normalized")
    inlines = [ContactInline, AddressInline, RelationshipInline]


@admin.register(PatientIdentifier)
class PatientIdentifierAdmin(admin.ModelAdmin):
    list_display = ("patient", "kind", "value_last4", "is_active")
    exclude = ("value_encrypted", "value_hash")


@admin.register(Consent)
class ConsentAdmin(admin.ModelAdmin):
    list_display = ("patient", "kind", "text_version", "granted_at", "withdrawn_at")
