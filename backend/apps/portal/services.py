"""Patient portal logic: create an online account, link an existing patient, log in.

Patients are created through the patients module's own service (register_patient),
so the UHID, duplicate check and consent record follow the same rules as the desk.
"""

import uuid

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction
from django.utils import timezone
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core.models import Facility
from apps.patients.models import Patient
from apps.patients.normalize import normalize_contact
from apps.patients.services import DuplicatePatientError, register_patient

from .models import PatientAccount


class PortalError(Exception):
    """A rule said no. `status` is the HTTP status the API should return."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def read_login(value):
    """The login box takes a phone or an email: '@' means email.
    Returns (field, normalised value), e.g. ("phone", "9800000001")."""
    value = (value or "").strip()
    if "@" in value:
        return "email", normalize_contact("email", value)
    return "phone", normalize_contact("mobile", value)


def _new_user(password):
    # Patients never type this username; it only has to be unique and
    # different from staff usernames. They log in with phone or email.
    return get_user_model().objects.create_user(username=f"patient-{uuid.uuid4().hex}", password=password)


def _login_taken(phone=None, email=None):
    taken = PatientAccount.objects.none()
    if phone:
        taken = taken | PatientAccount.objects.filter(phone=phone)
    if email:
        taken = taken | PatientAccount.objects.filter(email=email)
    return taken.exists()


@transaction.atomic
def register_account(*, name, sex, dob, phone=None, email=None, password):
    """A new patient registers online: creates the patient record (UHID) and the login."""
    phone = normalize_contact("mobile", phone) if phone else None
    email = normalize_contact("email", email) if email else None
    if not phone and not email:
        raise PortalError("Enter a phone number or an email.")
    if _login_taken(phone, email):
        raise PortalError("An account with this phone or email already exists. Please log in.", status=409)

    contacts = []
    if phone:
        contacts.append({"kind": "mobile", "value": phone, "is_primary": True})
    if email:
        contacts.append({"kind": "email", "value": email, "is_primary": True})
    facility = Facility.objects.get(code=settings.PORTAL_FACILITY_CODE)
    try:
        patient = register_patient(
            facility=facility,
            data={
                "name": name, "sex": sex, "dob": dob, "contacts": contacts,
                "consents": [{"kind": "treatment_and_data", "text_version": settings.PORTAL_PRIVACY_NOTICE_VERSION}],
            },
            registered_by=None,
        )
    except DuplicatePatientError:
        # Same name, sex and date of birth already registered: one person, one UHID.
        raise PortalError(
            "You may already be registered at the hospital. Use 'Link my record' with your UHID.", status=409,
        ) from None

    return PatientAccount.objects.create(
        user=_new_user(password), patient=patient, phone=phone, email=email, consent_at=timezone.now(),
    )


@transaction.atomic
def link_account(*, uhid, login, password):
    """A patient registered at the desk creates an online login for their existing record.
    They prove it is theirs with the UHID plus a phone or email already on the record."""
    field, value = read_login(login)
    patient = Patient.objects.filter(uhid__iexact=(uhid or "").strip()).first()
    contact_kind = "email" if field == "email" else "mobile"
    matches = (
        patient is not None
        and patient.status == Patient.Status.ACTIVE
        and value
        and patient.contacts.filter(kind=contact_kind, value_normalized=value).exists()
    )
    if not matches:
        # One message for every failure, so nobody can test which UHIDs or phones exist.
        raise PortalError("These details do not match our records.")
    if PatientAccount.objects.filter(patient=patient).exists():
        raise PortalError("This record already has an online account. Please log in.", status=409)
    if _login_taken(**{field: value}):
        raise PortalError("An account with this phone or email already exists. Please log in.", status=409)

    return PatientAccount.objects.create(
        user=_new_user(password), patient=patient, consent_at=timezone.now(), **{field: value},
    )


def log_in(*, login, password):
    """Phone or email plus password in; access and refresh tokens out."""
    field, value = read_login(login)
    account = (
        PatientAccount.objects.select_related("user").filter(is_active=True, **{field: value}).first()
        if value else None
    )
    if account is None or not account.user.is_active or not account.user.check_password(password):
        raise PortalError("Wrong phone/email or password.", status=401)
    refresh = RefreshToken.for_user(account.user)
    refresh["kind"] = "patient"          # lets the frontend tell patient and staff tokens apart
    return account, {"refresh": str(refresh), "access": str(refresh.access_token)}