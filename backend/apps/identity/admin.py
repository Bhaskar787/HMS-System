from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import PractitionerProfile, RoleAssignment, StaffProfile, User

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
