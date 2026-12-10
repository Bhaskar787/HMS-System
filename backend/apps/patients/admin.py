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
    """Browse and correct only. A patient needs a generated UHID, so
    registration goes through the registration service/API, never this form."""

    list_display = ("uhid", "name", "sex", "dob", "status", "registered_facility")
    list_filter = ("status", "sex", "registered_facility")
    search_fields = ("uhid", "name", "name_local")
    readonly_fields = ("uhid", "name_normalized")
    inlines = [ContactInline, AddressInline, RelationshipInline]

    def has_add_permission(self, request):
        return False


@admin.register(PatientIdentifier)
class PatientIdentifierAdmin(admin.ModelAdmin):
    """Identifiers hold encrypted values; create them with add_identifier()."""

    list_display = ("patient", "kind", "issuer", "value_last4", "is_active")
    exclude = ("value_encrypted", "value_hash")

    def has_add_permission(self, request):
        return False


@admin.register(Consent)
class ConsentAdmin(admin.ModelAdmin):
    """Consent is append-only: read-only here, withdrawn through Consent.withdraw()."""

    list_display = ("patient", "kind", "text_version", "granted_at", "withdrawn_at")

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False