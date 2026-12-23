"""Read-only patient queries that other screens and modules can use."""

import re

from apps.core.models import Facility

from django.db.models import Exists, OuterRef, Prefetch
from django.utils import timezone

from .models import Patient, PatientContact, PatientDepartmentAccessGrant
from .normalize import normalize_contact, normalize_name
from .uhid import is_valid_uhid

MIN_NAME_LENGTH = 3
MIN_PHONE_DIGITS = 7
DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100
_PHONE_LIKE = re.compile(r"[\d\s+\-()]+")  # \d also matches Devanagari digits


def search_patients(query, *, facility: Facility):
    """Find patients by UHID, phone or name from one search box.

    Returns (patients, kind). kind is "uhid", "phone", "name" or "none".
    - Merged records are never returned (they are retired).
    - Restricted patients (VIP, staff, HIV, psychiatry, MLC) are not returned
      by this selector until an explicit restricted-patient permission exists.
    - Deceased patients are returned; their status shows it.
    """
    text = (query or "").strip()
    # UHID grouping controls numbering and duplicate detection only. Patient
    # visibility remains scoped to the facility that registered the record.
    patients = visible_patient_queryset(facility)

    if is_valid_uhid(text.upper()):
        return patients.filter(uhid=text.upper()), "uhid"

    if _PHONE_LIKE.fullmatch(text):
        numbers = {normalize_contact("mobile", text), normalize_contact("landline", text)}
        numbers = {n for n in numbers if len(n) >= MIN_PHONE_DIGITS}
        if not numbers:
            return Patient.objects.none(), "none"
        found = patients.filter(contacts__value_normalized__in=numbers, contacts__is_current=True).distinct()
        return found.order_by("name_normalized", "pk"), "phone"

    name = normalize_name(text)
    if len(name) < MIN_NAME_LENGTH:
        return Patient.objects.none(), "none"
    found = patients.filter(name_normalized__contains=name)
    return found.order_by("name_normalized", "pk"), "name"


def visible_patient_queryset(facility: Facility):
    """Common privacy boundary for patient search, directory and detail lists."""
    return Patient.objects.filter(registered_facility=facility, is_restricted=False).exclude(
        status=Patient.Status.MERGED
    )


DIRECTORY_ORDERING = {
    "name": ("name_normalized", "pk"),
    "-name": ("-name_normalized", "pk"),
    "uhid": ("uhid", "pk"),
    "-uhid": ("-uhid", "pk"),
    "registration_date": ("created_at", "pk"),
    "-registration_date": ("-created_at", "pk"),
    "date_of_birth": ("dob", "pk"),
    "-date_of_birth": ("-dob", "pk"),
}


def directory_patients(*, facility: Facility, filters: dict):
    """Return a bounded, facility-visible Patient queryset and safe search kind.

    The queryset stays database-backed; primary contacts are prefetched for a
    masked directory display. Search reuses the established UHID/phone/name
    selector so the legacy search endpoint and directory share its rules.
    """
    patients = visible_patient_queryset(facility)
    search_text = (filters.get("search") or filters.get("q") or "").strip()
    search_kind = "none"
    if search_text:
        matches, search_kind = search_patients(search_text, facility=facility)
        patients = patients.filter(pk__in=matches.values("pk"))

    uhid = filters.get("uhid")
    if uhid:
        patients = patients.filter(uhid=uhid)
        search_kind = "uhid"
    if filters.get("gender"):
        patients = patients.filter(sex=filters["gender"])
    if filters.get("date_from"):
        patients = patients.filter(created_at__date__gte=filters["date_from"])
    if filters.get("date_to"):
        patients = patients.filter(created_at__date__lte=filters["date_to"])

    ordering = filters.get("ordering", "-registration_date")
    patients = patients.order_by(*DIRECTORY_ORDERING[ordering]).select_related(
        "registered_facility", "category"
    ).prefetch_related(Prefetch(
        "contacts",
        queryset=PatientContact.objects.filter(
            is_primary=True, is_current=True,
            belongs_to=PatientContact.BelongsTo.SELF,
            kind__in=(PatientContact.Kind.MOBILE, PatientContact.Kind.LANDLINE),
        ).only("id", "patient_id", "kind", "value"),
        to_attr="directory_primary_contacts",
    ))
    return patients, search_kind


def patients_in_department(patients, *, facility, department):
    """A current explicit grant establishes scope, never operation permission."""
    if not facility or not department or department.facility_id != facility.pk:
        return patients.none()
    grants = PatientDepartmentAccessGrant.objects.filter(
        patient_id=OuterRef("pk"), facility=facility, facility__is_active=True,
        department=department, department__facility=facility, department__is_active=True,
        closed_at__isnull=True, expires_at__gt=timezone.now(),
        patient__registered_facility=facility, patient__is_restricted=False,
    ).exclude(patient__status=Patient.Status.MERGED)
    return patients.filter(Exists(grants), registered_facility=facility, is_restricted=False).exclude(
        status=Patient.Status.MERGED
    )


def authorized_patients(request, facility, permissions=("registration.read",)):
    from apps.identity.access import department_for_request, department_scope_is_valid, user_has_permission
    patients = visible_patient_queryset(facility)
    if not department_scope_is_valid(request):
        return patients.none()
    department = department_for_request(request)
    if not all(user_has_permission(request.user, p, facility=facility, department=department) for p in permissions):
        return patients.none()
    if all(user_has_permission(request.user, p, facility=facility) for p in permissions):
        return patients
    return patients_in_department(patients, facility=facility, department=department)
