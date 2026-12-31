"""Authoritative single-facility portal policy shared by public and private flows."""
from django.conf import settings
from rest_framework.exceptions import APIException, PermissionDenied

from apps.core.models import Facility, FacilityModule
from apps.core.modules import is_module_enabled


class PortalUnavailable(APIException):
    status_code = 503
    default_detail = "Patient portal services are temporarily unavailable. Please contact the hospital."
    default_code = "portal_unavailable"


class PortalBookingUnavailable(PortalUnavailable):
    default_detail = "Online booking is temporarily unavailable. Please contact the hospital."


def validate_portal_selection(request):
    """Client context may identify the configured facility, but cannot select another."""
    code = request.headers.get("X-Facility-Code")
    query_code = request.query_params.get("facility") if hasattr(request, "query_params") else None
    if any(value and value != settings.PORTAL_FACILITY_CODE for value in (code, query_code)):
        raise PermissionDenied("This portal is unavailable for the requested facility.")
    forbidden = {"facility_id", "facility_code", "department_id", "department_code"}
    if (forbidden | {"department"}).intersection(request.query_params) or (
        isinstance(request.data, dict) and
        (forbidden | {"facility", "department"}).intersection(request.data)
    ) or request.headers.get("X-Department-Code"):
        raise PermissionDenied("Portal facility selection is unavailable.")


def portal_facility(*modules, lock=False):
    """Resolve only the configured active facility and require its enabled modules."""
    facility = (Facility.objects.filter(code=settings.PORTAL_FACILITY_CODE, is_active=True).first()
                if settings.PORTAL_FACILITY_CODE else None)
    if facility is None:
        raise PortalUnavailable()
    required = ("portal", *modules)
    if lock:
        # Called inside the existing completion/booking transaction. Serialize with
        # module changes and facility deactivation before committing a mutation.
        from apps.scheduling.services import _share_lock
        if "registration" in required:
            # Registration already locks the facility group for UHID allocation.
            # Acquire that lock in the same order to avoid shared-lock upgrades.
            list(Facility.objects.select_for_update().filter(group_code=facility.group_code)
                 .order_by("pk").values_list("pk", flat=True))
        else:
            _share_lock(Facility, facility.pk)
        facility.refresh_from_db()
        if not facility.is_active or facility.code != settings.PORTAL_FACILITY_CODE:
            raise PortalUnavailable()
        flags = list(FacilityModule.objects.filter(
            facility=facility, module_id__in=required).order_by("module_id").values_list("pk", flat=True))
        for flag_id in flags:
            _share_lock(FacilityModule, flag_id)
    if not all(is_module_enabled(facility, code) for code in required):
        raise PermissionDenied("This portal service is currently unavailable. Please contact the hospital.")
    return facility


def portal_capabilities():
    from apps.scheduling.services import demo_confirmation_enabled
    facility = (Facility.objects.filter(code=settings.PORTAL_FACILITY_CODE, is_active=True).first()
                if settings.PORTAL_FACILITY_CODE else None)
    available = bool(facility and is_module_enabled(facility, "portal"))
    appointments = available and is_module_enabled(facility, "appointments")
    billing = available and is_module_enabled(facility, "billing")
    deposits = available and is_module_enabled(facility, "deposits")
    queue = available and is_module_enabled(facility, "queue")
    return {
        "portal_available": available,
        "registration_available": available and is_module_enabled(facility, "registration"),
        "appointments_available": appointments,
        "online_confirmation_available": appointments and demo_confirmation_enabled(),
        "booking_available": appointments and demo_confirmation_enabled(),
        "queue_available": queue,
        "billing_available": billing,
        "deposits_available": deposits,
        "online_payments_available": (billing or deposits) and settings.PAYMENT_MODE == "demo",
    }
