from rest_framework.throttling import SimpleRateThrottle


class PortalAuthThrottle(SimpleRateThrottle):
    """Limit register / link / login attempts per IP: stops bots creating
    accounts and password guessing. Rate in settings: "portal_auth"."""

    scope = "portal_auth"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}