"""Compatibility entry point for the authorized employment departure workflow."""
from rest_framework.exceptions import PermissionDenied


def mark_staff_left(staff, *, request=None, confirmation=None, reason=None, confirmed=False, password=""):
    """Departure requires an authorized, confirmed lifecycle operation."""
    if request is None:
        raise PermissionDenied("Use the authorized employment departure workflow.")
    from .lifecycle_services import apply
    apply(request, "staff", staff.pk, "depart", confirmation=confirmation,
          reason=reason, confirmed=confirmed, password=password)
    staff.refresh_from_db()
    return staff
