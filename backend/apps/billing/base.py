"""Shared by the billing services: errors, audit, locks and idempotency.

Lock order everywhere: module switch, patient, invoice, charges or refund, shift, number series.
"""
import hashlib
import json

from django.core.exceptions import ValidationError
from django.core.serializers.json import DjangoJSONEncoder

from apps.core.audit import record_security_event
from apps.core.models import Facility, FacilityModule
from apps.core.modules import is_module_enabled
from apps.patients.models import Patient


class BillingError(ValidationError):
    """A billing rule said no."""

    def __str__(self):
        return " ".join(self.messages)


class BillingConflict(BillingError):
    """Someone else got there first, or the record has moved on."""


def audit(request, user, facility, action, resource_type, resource_id, **metadata):
    record_security_event(
        request=request, actor=user, facility=facility, action=action, result="success",
        resource_type=resource_type, resource_id=resource_id, metadata=metadata)


def required(value, message) -> str:
    value = (value or "").strip()
    if not value:
        raise BillingError(message)
    return value


def hold_modules(facility, *modules):
    """Keep the modules from being switched off until this transaction ends."""
    from apps.scheduling.services import _share_lock
    _share_lock(Facility, facility.pk)
    for module in sorted(modules):
        for pk in FacilityModule.objects.filter(facility=facility, module_id=module).values_list("pk", flat=True):
            _share_lock(FacilityModule, pk)
        if not is_module_enabled(facility, module):
            raise BillingError(f"The {module} module is switched off.")


def lock_patient(patient_id, *, new_work=True) -> Patient:
    """Every change to a patient's account waits here, so balances cannot be spent twice.
    A merged record keeps its old bills but gets no new ones."""
    patient = Patient.objects.select_for_update(no_key=True).get(pk=patient_id)
    if new_work and patient.status == Patient.Status.MERGED:
        raise BillingError("This record was merged into another patient. Use the current record.")
    return patient


def fingerprint(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, cls=DjangoJSONEncoder, sort_keys=True).encode()).hexdigest()


def replay(model, facility, key, print_):
    """The row an earlier identical request made, or None. Call after lock_patient."""
    row = model.objects.filter(facility=facility, request_key=key).first()
    if row is not None and row.fingerprint != print_:
        raise BillingConflict("This request was already used for something else. Start again.")
    return row
