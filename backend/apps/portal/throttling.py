"""Portal request limits. OTP additionally uses its existing durable abuse counters."""
from rest_framework.throttling import SimpleRateThrottle


class PortalIPThrottle(SimpleRateThrottle):
    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class PortalAuthThrottle(PortalIPThrottle):
    scope = "portal_auth"


class PortalCapabilityThrottle(PortalIPThrottle):
    scope = "portal_capabilities"


class PortalPatientThrottle(SimpleRateThrottle):
    scope = "portal_patient"

    def get_cache_key(self, request, view):
        if not request.user or not request.user.is_authenticated:
            return None
        return self.cache_format % {"scope": self.scope, "ident": request.user.pk}


class PortalAvailabilityThrottle(PortalPatientThrottle):
    scope = "portal_availability"


class PortalBookingThrottle(PortalPatientThrottle):
    scope = "portal_booking"


class PortalCancelThrottle(PortalPatientThrottle):
    scope = "portal_cancel"


class PortalPatientIPThrottle(PortalIPThrottle):
    scope = "portal_patient_ip"


class PortalPaymentThrottle(PortalPatientThrottle):
    scope = "portal_payment"


class PortalShareReadThrottle(PortalIPThrottle):
    scope = "portal_share_read"
