from rest_framework.throttling import SimpleRateThrottle


class BoardThrottle(SimpleRateThrottle):
    """The public board page needs no login, so limit it per IP. A screen asks every
    10 seconds (6 a minute); the rate in settings ("queue_board") leaves room for
    several screens behind one hospital network address."""

    scope = "queue_board"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class TicketStatusThrottle(BoardThrottle):
    """The public ticket status page, per IP (rate "queue_ticket" in settings)."""

    scope = "queue_ticket"