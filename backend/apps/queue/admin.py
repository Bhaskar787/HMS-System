from django.contrib import admin
from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from rest_framework.exceptions import PermissionDenied

from apps.core.admin_security import FacilityScopedReadOnlyAdmin

from .models import DisplayBoard, WalkInTicket
from .authorization import queue_patients, queue_scope


class QueueScopedAdmin(FacilityScopedReadOnlyAdmin):
    department_lookup = "department"

    def history_view(self, request, object_id, extra_context=None):
        raise DjangoPermissionDenied

    def get_readonly_fields(self, request, obj=None):
        return self.fields

    def authorized_scope(self, request):
        try:
            scope = queue_scope(request, self.required_hms_permission)
        except PermissionDenied:
            return None
        from apps.core.models import Department, Facility
        facility = Facility.objects.filter(pk=scope.facility_id).first()
        department = Department.objects.filter(pk=scope.department_id).first() if scope.department_id else None
        return (facility, department) if facility else None


@admin.register(WalkInTicket)
class WalkInTicketAdmin(QueueScopedAdmin):
    """Read-only, like every admin page: tickets change only through the queue services."""

    required_hms_permission = "queue.read"
    list_display = ("session_date", "token", "practitioner", "patient_reference", "status", "priority_reason", "room")
    fields = ("session_date", "token", "practitioner", "patient_reference", "status", "priority_reason", "room")
    list_filter = ("status", "priority_reason", "session_date")
    search_fields = ("patient__uhid", "patient__name")
    ordering = ("-session_date", "token_number")

    @admin.display(description="Patient reference")
    def patient_reference(self, obj):
        return "••••" + obj.patient.uhid[-4:]

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        try:
            scope = queue_scope(request, self.required_hms_permission)
            from .authorization import scoped_departments
            from django.db.models import Q
            allowed = Q(pk__in=[])
            for department in scoped_departments(scope):
                allowed |= Q(department=department, patient__in=queue_patients(scope, department).values("pk"))
            return queryset.filter(allowed)
        except PermissionDenied:
            return queryset.none()


@admin.register(DisplayBoard)
class DisplayBoardAdmin(QueueScopedAdmin):
    """Read-only; boards are managed through /api/v1/queue/boards/."""

    required_hms_permission = "admin.read"
    list_display = ("name", "department", "is_active")
    list_filter = ("is_active",)
    fields = ("name", "department", "is_active")
    exclude = ("code",)
