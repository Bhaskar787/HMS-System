from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core import crypto
from apps.core.models import Facility
from apps.core.services import next_number

from .models import (
    Consent,
    Patient,
    PatientAddress,
    PatientCategory,
    PatientContact,
    PatientIdentifier,
    PatientRelationship,
)
from .normalize import normalize_contact, normalize_name
from .uhid import format_uhid


class DuplicateIdentifierError(Exception):
    """An active identifier with the same kind, issuer and number already
    exists. .patient is the record that holds it (the registration API turns
    this into a 409 with the candidate)."""

    def __init__(self, patient: Patient):
        super().__init__(f"Identifier already registered to {patient.uhid}")
        self.patient = patient


class DuplicatePatientError(Exception):
    def __init__(self, patient: Patient):
        super().__init__(f"A matching patient already exists: {patient.uhid}.")
        self.patient = patient


@transaction.atomic
def register_patient(*, facility, data, registered_by):
    """Atomically create a patient and all registration-time related records.

    The UHID counter is locked in this same transaction. Any validation,
    identifier conflict, or database failure rolls back the patient, related
    records, and counter together.
    """
    # Serialize registrations within the facility group so simultaneous branch
    # requests cannot create duplicate MPI entries for the same patient.
    locked_facilities = list(
        Facility.objects.select_for_update()
        .filter(group_code=facility.group_code)
        .order_by("pk")
    )
    facility = next((row for row in locked_facilities if row.pk == facility.pk), None)
    if facility is None or not facility.is_active:
        raise DjangoValidationError("Registration is unavailable at this facility.")
    name_normalized = normalize_name(data["name"])
    candidate = (
        Patient.objects.select_for_update()
        .filter(
            registered_facility__group_code=facility.group_code,
            name_normalized=name_normalized,
            dob=data["dob"],
            sex=data["sex"],
        )
        .first()
    )
    if candidate is not None:
        raise DuplicatePatientError(candidate)

    category = data.get("category")
    patient = Patient(
        uhid=generate_uhid(facility),
        tenant=facility.tenant,
        registered_facility=facility,
        name=data["name"].strip(),
        name_local=data.get("name_local", "").strip(),
        sex=data["sex"],
        dob=data["dob"],
        dob_is_estimated=data.get("dob_is_estimated", False),
        category=category,
    )
    patient.name_normalized = name_normalized
    patient.full_clean()
    patient.save()

    for item in data.get("contacts", []):
        contact = PatientContact(patient=patient, **item)
        contact.value_normalized = normalize_contact(contact.kind, contact.value)
        contact.full_clean()
        contact.save()

    for item in data.get("addresses", []):
        address = PatientAddress(patient=patient, **item)
        address.full_clean()
        address.save()

    for item in data.get("relationships", []):
        related_uhid = item.pop("related_uhid", None)
        related_patient = None
        if related_uhid:
            related_patient = Patient.objects.filter(
                uhid=related_uhid, registered_facility=facility, is_restricted=False,
            ).exclude(status=Patient.Status.MERGED).first()
            if related_patient is None:
                raise DjangoValidationError({"relationships": "Related patient was not found at this facility."})
        relationship = PatientRelationship(patient=patient, related_patient=related_patient, **item)
        relationship.full_clean()
        relationship.save()

    for item in data.get("identifiers", []):
        add_identifier(
            patient,
            item["kind"],
            item["value"],
            item.get("issuer", ""),
        )

    for item in data.get("consents", []):
        Consent.objects.create(
            patient=patient,
            kind=item["kind"],
            text_version=item["text_version"],
            granted_at=timezone.now(),
            captured_by=registered_by,
        )

    return patient


UNKNOWN_NAME = "Unknown patient"


@transaction.atomic
def register_unknown_patient(*, facility, sex, estimated_age=None):
    """An unidentified emergency patient. Each gets their own record, named after its UHID:
    two unknown patients are never treated as duplicates of each other. Identification
    later goes through the correction service, and a merge if they were already registered."""
    facility = Facility.objects.select_for_update().get(pk=facility.pk)
    if not facility.is_active:
        raise DjangoValidationError("Registration is unavailable at this facility.")
    uhid = generate_uhid(facility)
    dob = None
    if estimated_age is not None:
        dob = timezone.localdate().replace(month=1, day=1)
        dob = dob.replace(year=dob.year - estimated_age)
    patient = Patient(
        uhid=uhid, tenant=facility.tenant, registered_facility=facility, name=f"{UNKNOWN_NAME} {uhid}",
        sex=sex, dob=dob, dob_is_estimated=dob is not None, status=Patient.Status.UNKNOWN,
    )
    patient.name_normalized = normalize_name(patient.name)
    patient.full_clean()
    patient.save()
    return patient


def is_deceased(patient: Patient) -> bool:
    """Includes an unknown patient who died: they keep the status "unknown" until identified."""
    from apps.emergency.selectors import died_in_emergency
    from apps.ipd.selectors import died_on_a_ward
    return patient.status == Patient.Status.DECEASED or died_in_emergency(patient) or died_on_a_ward(patient)


def is_identified(patient: Patient) -> bool:
    """An unknown patient counts as identified once they have a real name and a date of birth."""
    return patient.dob is not None and not normalize_name(patient.name).startswith("unknown")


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
