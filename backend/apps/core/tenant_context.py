from contextlib import contextmanager
from contextvars import ContextVar

from django.db import connection, models

_current_tenant_id: ContextVar[str | None] = ContextVar("hms_current_tenant_id", default=None)


class TenantScopedManagerMixin:
    """Filter default queryset to the active tenant when tenant_context / request tenant is set."""

    def get_queryset(self):
        qs = super().get_queryset()
        tenant_id = get_current_tenant_id()
        if tenant_id:
            return qs.filter(tenant_id=tenant_id)
        return qs


class TenantScopedManager(TenantScopedManagerMixin, models.Manager):
    pass


def get_current_tenant_id() -> str | None:
    return _current_tenant_id.get()


def set_current_tenant_id(tenant_id: str | None):
    value = str(tenant_id) if tenant_id else None
    return _current_tenant_id.set(value)


def reset_current_tenant_id(token) -> None:
    _current_tenant_id.reset(token)


def apply_rls_tenant_id(tenant_id: str | None) -> None:
    """Bind the active tenant UUID on PostgreSQL for row-level security policies."""
    if connection.vendor != "postgresql" or connection.needs_rollback:
        return
    value = str(tenant_id) if tenant_id else ""
    is_local = bool(connection.in_atomic_block)
    with connection.cursor() as cursor:
        cursor.execute("SELECT set_config('app.current_tenant_id', %s, %s)", [value, is_local])


@contextmanager
def tenant_context(tenant_or_id):
    """Execute DB work scoped to one tenant (both Python context and PostgreSQL RLS)."""
    tenant_id = str(getattr(tenant_or_id, "pk", tenant_or_id)) if tenant_or_id else None
    previous = get_current_tenant_id()
    token = set_current_tenant_id(tenant_id)
    apply_rls_tenant_id(tenant_id)
    try:
        yield tenant_id
    finally:
        reset_current_tenant_id(token)
        apply_rls_tenant_id(previous)
