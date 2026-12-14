from .audit_context import reset_current_user_id, set_current_user_id


class AuditUserMiddleware:
    """Remember the session user for the length of one request and always
    clear it afterwards, so a worker thread never leaks one user's identity
    into the next request. Place it after AuthenticationMiddleware."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        user_id = user.pk if user is not None and user.is_authenticated else None
        token = set_current_user_id(user_id)
        try:
            return self.get_response(request)
        finally:
            reset_current_user_id(token)