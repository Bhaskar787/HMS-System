from rest_framework.throttling import SimpleRateThrottle


def _username(request) -> str:
    data = request.data
    value = data.get("username", "") if hasattr(data, "get") else ""
    return str(value).strip().lower()[:150]


class LoginUserThrottle(SimpleRateThrottle):
    """Limit login attempts per (IP, username): stops password guessing on
    one account without locking out a whole ward that shares one IP."""

    scope = "login"

    def get_cache_key(self, request, view):
        ident = f"{self.get_ident(request)}:{_username(request)}"
        return self.cache_format % {"scope": self.scope, "ident": ident}


class LoginIPThrottle(SimpleRateThrottle):
    """Limit total login attempts per IP: stops one machine trying many usernames."""

    scope = "login_ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}

class PasswordCredentialThrottle(SimpleRateThrottle):
    scope = "password_credential"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}
