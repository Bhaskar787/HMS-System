from django.contrib import admin

from apps.identity.access import (
    department_for_request,
    department_scope_is_valid,
    facility_for_request,
    user_has_permission,
)

from .selectors import patients_in_department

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


class PatientReadOnlyAdmin(admin.ModelAdmin):
    """Apply the existing registration-read policy to safe admin diagnostics."""

    actions = None

    def authorized_facility(self, request):
        if not department_scope_is_valid(request):
            return None
        facility = facility_for_request(request)
        if facility is None:
            return None
        if not user_has_permission(
            request.user,
            "registration.read",
            facility=facility,
            department=department_for_request(request),
        ):
            return None
        return facility

    def has_view_permission(self, request, obj=None):
        return (
            super().has_view_permission(request, obj)
            and self.authorized_facility(request) is not None
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def visible_patients(self, request, *, include_merged=False):
        facility = self.authorized_facility(request)
        if facility is None:
            return Patient.objects.none()
        patients = Patient.objects.filter(
            registered_facility=facility,
            is_restricted=False,
        )
        if not include_merged:
            patients = patients.exclude(status=Patient.Status.MERGED)
        if not user_has_permission(request.user, "registration.read", facility=facility):
            patients = patients_in_department(
                patients, facility=facility, department=department_for_request(request)
            )
        return patients

    def get_queryset(self, request):
        if self.authorized_facility(request) is None:
            return super().get_queryset(request).none()
        return super().get_queryset(request)


@admin.register(PatientCategory)
class PatientCategoryAdmin(PatientReadOnlyAdmin):
    list_display = ("code", "name", "is_active")
    fields = ("code", "name", "is_active", "created_at", "updated_at", "created_by", "updated_by")

    def get_queryset(self, request):
        return super().get_queryset(request).order_by("name")


@admin.register(Patient)
class PatientAdmin(PatientReadOnlyAdmin):
    """Read-only identity diagnostics; registration and correction stay in APIs."""

    list_display = ("uhid", "name", "sex", "status", "registered_facility")
    list_filter = ("status", "sex")
    search_fields = ("uhid", "name", "name_local")
    fields = (
        "id",
        "uhid",
        "registered_facility",
        "name",
        "name_local",
        "name_normalized",
        "sex",
        "dob",
        "dob_is_estimated",
        "category",
        "status",
        "merged_into",
        "is_restricted",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    )

    def get_queryset(self, request):
        return self.visible_patients(request).select_related(
            "registered_facility", "category", "created_by", "updated_by"
        )


@admin.register(PatientIdentifier)
class PatientIdentifierAdmin(PatientReadOnlyAdmin):
    """Expose only identifier metadata and last four; never expose ciphertext/hash."""

    list_display = ("patient", "kind", "issuer", "value_last4", "is_active")
    list_filter = ("kind", "is_active")
    search_fields = ()
    fields = (
        "patient",
        "kind",
        "issuer",
        "value_last4",
        "is_active",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    )

    def get_queryset(self, request):
        return super().get_queryset(request).filter(
            patient__in=self.visible_patients(request), is_active=True
        ).select_related("patient", "created_by", "updated_by")


@admin.register(Consent)
class ConsentAdmin(PatientReadOnlyAdmin):
    """Consent is append-only; recording and withdrawal remain in services."""

    list_display = ("patient", "kind", "text_version", "granted_at", "withdrawn_at")
    list_filter = ("kind",)
    fields = (
        "patient",
        "kind",
        "text_version",
        "granted_at",
        "withdrawn_at",
        "captured_by",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    )

    def get_queryset(self, request):
        return super().get_queryset(request).filter(
            patient__in=self.visible_patients(request)
        ).select_related("patient", "captured_by", "created_by", "updated_by")


@admin.register(PatientMerge)
class PatientMergeAdmin(PatientReadOnlyAdmin):
    """Show scoped merge metadata; omit free-text reason and PHI snapshot."""

    list_display = (
        "survivor",
        "merged_patient",
        "requested_by",
        "approved_by",
        "merged_at",
        "unmerged_at",
    )
    list_filter = ("unmerged_at",)
    search_fields = ()
    fields = (
        "survivor",
        "merged_patient",
        "requested_by",
        "approved_by",
        "merged_at",
        "unmerged_at",
        "unmerged_by",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    )

    def has_view_permission(self, request, obj=None):
        from .merge_services import granted
        facility = self.authorized_facility(request)
        return bool(
            facility and super().has_view_permission(request, obj)
            and request.user.has_perm("patients.view_patientmerge")
            and granted(request.user, facility, "registration.read_merge_history")
            and granted(request.user, facility, "registration.read")
        )

    def get_queryset(self, request):
        facility = self.authorized_facility(request)
        if facility is None or not self.has_view_permission(request):
            return super().get_queryset(request).none()
        return super().get_queryset(request).filter(
            survivor__registered_facility=facility,
            survivor__is_restricted=False,
            merged_patient__registered_facility=facility,
            merged_patient__is_restricted=False,
        ).select_related(
            "survivor", "merged_patient", "requested_by", "approved_by", "unmerged_by",
            "created_by", "updated_by",
        )


# Contact, address, and relationship records remain intentionally unregistered.
# The former editable inlines are removed so no related-object selectors or
# mutation forms can bypass registration, verification, or ownership checks.
