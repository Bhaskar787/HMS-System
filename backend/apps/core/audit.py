from .models import SecurityAuditEvent


def record_security_event(
    *, request, action, result, actor=None, facility=None, resource_type="", resource_id="", metadata=None
):
    """Write a small security audit record without credentials or patient data."""
    remote_addr = request.META.get("REMOTE_ADDR") if request is not None else None
    return SecurityAuditEvent.objects.create(
        actor=actor,
        facility=facility,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else "",
        result=result,
        remote_addr=remote_addr,
        metadata=metadata or {},
    )
