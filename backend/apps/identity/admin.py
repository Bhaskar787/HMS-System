from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import (
    ModulePermission,
    PractitionerProfile,
    RoleAssignment,
    RolePermission,
    RolePermissionChange,
    StaffProfile,
    User,
)

admin.site.register(User, UserAdmin)


@admin.register(StaffProfile)
class StaffProfileAdmin(admin.ModelAdmin):
    list_display = ("staff_code", "full_name", "facility", "department", "status", "user")
    list_filter = ("facility", "status")
    search_fields = ("staff_code", "full_name", "phone")


@admin.register(PractitionerProfile)
class PractitionerProfileAdmin(admin.ModelAdmin):
    list_display = ("staff", "council", "registration_no", "specialty", "valid_until")


@admin.register(RoleAssignment)
class RoleAssignmentAdmin(admin.ModelAdmin):
    list_display = ("user", "group", "facility", "department", "valid_from", "valid_to")
    list_filter = ("group", "facility")


@admin.register(ModulePermission)
class ModulePermissionAdmin(admin.ModelAdmin):
    list_display = ("code", "module", "action")
    list_filter = ("action", "module")
    search_fields = ("code",)


@admin.register(RolePermission)
class RolePermissionAdmin(admin.ModelAdmin):
    list_display = ("group", "permission")
    list_filter = ("group",)


@admin.register(RolePermissionChange)
class RolePermissionChangeAdmin(admin.ModelAdmin):
    list_display = ("group", "scope", "changed_by", "changed_at")
    list_filter = ("scope", "group")
    readonly_fields = (
        "group", "changed_by", "scope", "permissions_before", "permissions_after", "changed_at",
    )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
