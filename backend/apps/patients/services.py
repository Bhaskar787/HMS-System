from django.db import IntegrityError, transaction

from apps.core import crypto
from apps.core.models import Facility
from apps.core.services import next_number

from .models import Patient, PatientIdentifier
from .uhid import format_uhid


class DuplicateIdentifierError(Exception):
    """An active identifier with the same kind, issuer and number already
    exists. .patient is the record that holds it (the registration API turns
    this into a 409 with the candidate)."""

    def __init__(self, patient: Patient):
        super().__init__(f"Identifier already registered to {patient.uhid}")
        self.patient = patient


def generate_uhid(facility: Facility) -> str:
    """UHID numbering is shared by every branch of a facility group, so one
    person never gets two UHIDs.

    Must be called inside transaction.atomic(), in the same transaction that
    creates the patient, so a failed registration does not burn a number
    (next_number raises if it is not)."""
    number = next_number(scope=facility.group_code, series_type="UHID")
    return format_uhid(facility.group_code, number)


def add_identifier(patient: Patient, kind: str, value: str, issuer: str = "") -> PatientIdentifier:
    """Store a citizenship, national ID, passport, scheme or legacy number:
    encrypted, with a keyed hash for lookup and the last 4 characters for
    display. Raises DuplicateIdentifierError if another active record has it."""
    key = crypto.normalize_identifier(value)
    if not key:
        raise ValueError("Identifier value is empty.")
    value_hash = crypto.lookup_hash(value)

    existing = (
        PatientIdentifier.objects.select_related("patient")
        .filter(kind=kind, issuer=issuer, value_hash=value_hash, is_active=True)
        .first()
    )
    if existing is not None:
        raise DuplicateIdentifierError(existing.patient)

    try:
        with transaction.atomic():
            return PatientIdentifier.objects.create(
                patient=patient,
                kind=kind,
                issuer=issuer,
                value_encrypted=crypto.encrypt(value.strip()),
                value_hash=value_hash,
                value_last4=key[-4:],
            )
    except IntegrityError:
        # Lost a race with a concurrent registration; the constraint caught it.
        existing = PatientIdentifier.objects.select_related("patient").get(
            kind=kind, issuer=issuer, value_hash=value_hash, is_active=True
        )
        raise DuplicateIdentifierError(existing.patient) from None