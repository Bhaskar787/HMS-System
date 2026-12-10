from rest_framework.exceptions import PermissionDenied
from rest_framework.views import exception_handler as drf_exception_handler

from .errors import ModuleDisabledError, ModuleLockedError


def exception_handler(exc, context):
    if isinstance(exc, ModuleDisabledError):
        exc = PermissionDenied(detail=str(exc))
    elif isinstance(exc, ModuleLockedError):
        from rest_framework.exceptions import ValidationError

        exc = ValidationError({"detail": str(exc)})
    return drf_exception_handler(exc, context)
