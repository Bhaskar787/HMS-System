from django.contrib import admin
from django.contrib.auth.models import Group
from rest_framework_simplejwt.token_blacklist.admin import (
    BlacklistedTokenAdmin as SimpleJWTBlacklistedTokenAdmin,
    OutstandingTokenAdmin as SimpleJWTOutstandingTokenAdmin,
)
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.core.admin_security import FacilityScopedReadOnlyAdmin, SystemDiagnosticAdminMixin

from .models import (
    ModulePermission,
    PractitionerProfile,
    RoleAssignment,
    RolePermission,
    RolePermissionChange,
    RolePermissionCustomization,
    StaffProfile,
    User,
)

@admin.register(User)
class SafeUserAdmin(FacilityScopedReadOnlyAdmin):
    """Show scoped account diagnostics without exposing credentials or privilege controls."""

    required_hms_permission = "admin.write"
    facility_lookup = "staff_profile__facility"
    department_lookup = "staff_profile__department"
    fields = (
        "username",
        "email",
        "first_name",
        "last_name",
        "is_active",
        "must_change_password",
        "date_joined",
        "last_login",
    )
    list_display = ("username", "email", "is_active", "must_change_password")
    list_filter = ("is_active", "must_change_password")
    search_fields = ("username", "email", "first_name", "last_name")
    ordering = ("username",)
    list_select_related = ("staff_profile", "staff_profile__facility", "staff_profile__department")


class SafeOutstandingTokenAdmin(SystemDiagnosticAdminMixin, SimpleJWTOutstandingTokenAdmin):
    """Expose token metadata without ever rendering the stored credential."""

    fields = ("jti", "user", "created_at", "expires_at")
    readonly_fields = fields
    exclude = ("token",)
    actions = None

    def has_change_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        # SimpleJWT's default returns every model field, including ``token``.
        # Restrict detail forms explicitly so a future field-list change cannot
        # accidentally render the stored refresh credential.
        return self.fields


class ReadOnlyBlacklistedTokenAdmin(SystemDiagnosticAdminMixin, SimpleJWTBlacklistedTokenAdmin):
    """Allow diagnostics while keeping blacklist entries immutable in admin."""

    fields = (
        "token_jti",
        "token_user",
        "token_created_at",
        "token_expires_at",
        "blacklisted_at",
    )
    readonly_fields = fields
    actions = None

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


# SimpleJWT registers these admins during app autodiscovery. Replace those
# registrations after its admin module has loaded so custom admin URLs retain
# the package's model labels and permissions.
admin.site.unregister(OutstandingToken)
admin.site.unregister(BlacklistedToken)
admin.site.register(OutstandingToken, SafeOutstandingTokenAdmin)
admin.site.register(BlacklistedToken, ReadOnlyBlacklistedTokenAdmin)


class ReadOnlyRBACAdmin(SystemDiagnosticAdminMixin, admin.ModelAdmin):
    """Keep diagnostics available while routing all RBAC changes through APIs."""

    actions = None

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class ReadOnlyRoleGroupAdmin(ReadOnlyRBACAdmin):
    list_display = ("name",)
    fields = ("name",)
    readonly_fields = ("name",)


# Groups are the role records referenced by RoleAssignment and RolePermission.
# Their names/grants are maintained by the seeded catalog and RBAC API, so
# Django's default GroupAdmin must not create, rename, grant permissions to,
# or delete roles outside those workflows.
admin.site.unregister(Group)
admin.site.register(Group, ReadOnlyRoleGroupAdmin)


@admin.register(StaffProfile)
class StaffProfileAdmin(FacilityScopedReadOnlyAdmin):
    required_hms_permission = "admin.write"
    facility_lookup = "facility"
    department_lookup = "department"
    list_display = ("staff_code", "full_name", "facility", "department", "status", "user")
    list_filter = ("status",)
    search_fields = ("staff_code", "full_name", "user__username")
    list_select_related = ("facility", "department", "user")


@admin.register(PractitionerProfile)
class PractitionerProfileAdmin(FacilityScopedReadOnlyAdmin):
    required_hms_permission = "admin.write"
    facility_lookup = "staff__facility"
    department_lookup = "staff__department"
    list_display = ("staff", "council", "specialty", "valid_until")
    list_filter = ("council",)
    search_fields = ("staff__staff_code", "staff__full_name", "specialty")
    list_select_related = ("staff", "staff__facility", "staff__department")


@admin.register(RoleAssignment)
class RoleAssignmentAdmin(FacilityScopedReadOnlyAdmin):
    facility_lookup = "facility"
    department_lookup = "department"
    list_display = ("user", "group", "facility", "department", "valid_from", "valid_to")
    list_filter = ("group",)

    def get_queryset(self, request):
        queryset = super().get_queryset(request).select_related(
            "user", "group", "facility", "department"
        )
        return queryset


@admin.register(ModulePermission)
class ModulePermissionAdmin(ReadOnlyRBACAdmin):
    list_display = ("code", "module", "action")
    list_filter = ("action", "module")
    search_fields = ("code",)


@admin.register(RolePermission)
class RolePermissionAdmin(ReadOnlyRBACAdmin):
    list_display = ("group", "permission")
    list_filter = ("group",)


@admin.register(RolePermissionChange)
class RolePermissionChangeAdmin(ReadOnlyRBACAdmin):
    list_display = ("group", "scope", "changed_by", "changed_at")
    list_filter = ("scope", "group")
    readonly_fields = (
        "group", "changed_by", "scope", "permissions_before", "permissions_after", "changed_at",
    )



@admin.register(RolePermissionCustomization)
class RolePermissionCustomizationAdmin(ReadOnlyRBACAdmin):
    list_display = ("group", "customized_by", "customized_at")
    fields = ("group", "customized_by", "customized_at")
    readonly_fields = fields
