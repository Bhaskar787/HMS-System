from django.contrib import admin

from apps.core.admin_security import FacilityScopedReadOnlyAdmin

from .models import WalkInTicket


@admin.register(WalkInTicket)
class WalkInTicketAdmin(FacilityScopedReadOnlyAdmin):
    """Read-only, like every admin page: tickets change only through the queue services."""

    required_hms_permission = "queue.read"
    list_display = ("session_date", "token", "practitioner", "patient", "status", "priority_reason", "room")
    list_filter = ("status", "priority_reason", "session_date")
    search_fields = ("patient__uhid", "patient__name")
    ordering = ("-session_date", "token_number")