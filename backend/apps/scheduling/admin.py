from django.contrib import admin

from apps.identity.access import (
    department_for_request,
    department_scope_is_valid,
    facility_for_request,
    user_has_permission,
)
from apps.identity.models import PractitionerProfile, StaffProfile
from apps.identity.selectors import active_role_assignments

from .models import Appointment, DoctorSchedule, Slot


class SchedulingReadOnlyAdmin(admin.ModelAdmin):
    

    actions = None
    inlines = ()
    autocomplete_fields = ()
    raw_id_fields = ()

    def authorized_scope(self, request):
        if not department_scope_is_valid(request):
            return None
        facility = facility_for_request(request)
        if facility is None:
            return None
        department = department_for_request(request)
        if not user_has_permission(
            request.user,
            "appointments.read",
            facility=facility,
            department=department,
        ):
            return None
        return facility, department

    def has_view_permission(self, request, obj=None):
        return (
            super().has_view_permission(request, obj)
            and self.authorized_scope(request) is not None
        )

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        return tuple(field.name for field in self.model._meta.fields)

    def get_queryset(self, request):
        scope = self.authorized_scope(request)
        if scope is None:
            return super().get_queryset(request).none()
        facility, department = scope
        queryset = super().get_queryset(request).filter(facility=facility)
        if department is not None:
            queryset = queryset.filter(department=department)
        return queryset


@admin.register(DoctorSchedule)
class DoctorScheduleAdmin(SchedulingReadOnlyAdmin):
    fields = (
        "facility",
        "department",
        "practitioner",
        "weekday",
        "start_time",
        "end_time",
        "slot_minutes",
        "session_type",
        "room",
        "walk_in_cutoff_minutes",
        "valid_from",
        "valid_to",
        "is_active",
        "created_at",
        "updated_at",
    )
    list_display = (
        "practitioner",
        "department",
        "weekday",
        "start_time",
        "end_time",
        "slot_minutes",
        "session_type",
        "room",
        "valid_from",
        "valid_to",
        "is_active",
    )
    list_filter = ("weekday", "session_type", "is_active")
    search_fields = ("practitioner__staff__full_name",)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            "facility", "department", "practitioner__staff"
        )


@admin.register(Slot)
class SlotAdmin(SchedulingReadOnlyAdmin):
    fields = (
        "schedule",
        "facility",
        "department",
        "practitioner",
        "start_at",
        "end_at",
        "is_blocked",
        "created_at",
        "updated_at",
    )
    list_display = (
        "start_at",
        "end_at",
        "practitioner",
        "department",
        "is_blocked",
    )
    list_filter = ("is_blocked",)
    date_hierarchy = "start_at"
    search_fields = ("practitioner__staff__full_name",)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related(
            "schedule", "facility", "department", "practitioner__staff"
        )


@admin.register(Appointment)
class AppointmentAdmin(SchedulingReadOnlyAdmin):
    fields = (
        "id",
        "patient",
        "slot",
        "practitioner",
        "appointment_date",
        "status",
        "channel",
        "hold_expires_at",
        "checked_in_at",
        "cancelled_at",
        "cancel_reason",
        "rescheduled_from",
        "created_at",
        "updated_at",
    )
    list_display = (
        "id",
        "appointment_date",
        "slot",
        "practitioner",
        "status",
        "channel",
    )
    list_filter = ("status", "channel", "appointment_date")
    date_hierarchy = "appointment_date"
    search_fields = ("practitioner__staff__full_name",)

    def _can_manage_facility_appointments(self, request, facility, department):
        return any(
            user_has_permission(
                request.user,
                code,
                facility=facility,
                department=department,
            )
            for code in ("appointments.write", "admin.write")
        )

    def get_queryset(self, request):
        scope = self.authorized_scope(request)
        if scope is None:
            return super().get_queryset(request).none()
        facility, department = scope
        queryset = Appointment.objects.select_related(
            "patient",
            "patient__registered_facility",
            "slot__department",
            "slot__facility",
            "practitioner__staff",
            "rescheduled_from",
        ).filter(
            slot__facility=facility,
            patient__registered_facility=facility,
            patient__is_restricted=False,
        ).exclude(patient__status="merged")
        if department is not None:
            queryset = queryset.filter(slot__department=department)

        is_doctor = active_role_assignments(request.user).filter(
            facility=facility,
            group__name="Doctor",
        ).exists()
        if is_doctor and not self._can_manage_facility_appointments(
            request, facility, department
        ):
            practitioner_id = PractitionerProfile.objects.filter(
                staff__user=request.user,
                staff__facility=facility,
                staff__status=StaffProfile.Status.ACTIVE,
            ).values_list("pk", flat=True).first()
            if practitioner_id is None:
                return queryset.none()
            queryset = queryset.filter(practitioner_id=practitioner_id)
        return queryset