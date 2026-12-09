"""Who is acting right now, so AuditedModel can fill created_by / updated_by.

Set by AuditUserMiddleware (session users, admin) and AuditJWTAuthentication
(API users), and cleared when the request ends. Code that runs outside a
request (management commands, tasks) can use acting_as().
"""

from contextlib import contextmanager
from contextvars import ContextVar

_current_user_id: ContextVar = ContextVar("current_user_id", default=None)


def get_current_user_id():
    return _current_user_id.get()


def set_current_user_id(user_id):
    return _current_user_id.set(user_id)


def reset_current_user_id(token):
    _current_user_id.reset(token)


@contextmanager
def acting_as(user):
    token = _current_user_id.set(getattr(user, "pk", None))
    try:
        yield
    finally:
        _current_user_id.reset(token)