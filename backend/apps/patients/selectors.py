"""Read-only patient queries that other screens and modules can use."""

import re

from .models import Patient
from .normalize import normalize_contact, normalize_name
from .uhid import is_valid_uhid

MAX_RESULTS = 20
MIN_NAME_LENGTH = 3
MIN_PHONE_DIGITS = 7
_PHONE_LIKE = re.compile(r"[\d\s+\-()]+")  # \d also matches Devanagari digits


def search_patients(query):
    """Find patients by UHID, phone or name from one search box.

    Returns (patients, kind). kind is "uhid", "phone", "name" or "none".
    - Merged records are never returned (they are retired).
    - Restricted patients (VIP, staff, HIV, psychiatry, MLC) are found only by
      exact UHID, never by name or phone, until role rules for them exist.
    - Deceased patients are returned; their status shows it.
    """
    text = (query or "").strip()
    patients = Patient.objects.exclude(status=Patient.Status.MERGED)

    if is_valid_uhid(text.upper()):
        return patients.filter(uhid=text.upper()), "uhid"

    patients = patients.filter(is_restricted=False)

    if _PHONE_LIKE.fullmatch(text):
        numbers = {normalize_contact("mobile", text), normalize_contact("landline", text)}
        numbers = {n for n in numbers if len(n) >= MIN_PHONE_DIGITS}
        if not numbers:
            return Patient.objects.none(), "none"
        found = patients.filter(contacts__value_normalized__in=numbers).distinct()
        return found.order_by("name_normalized")[:MAX_RESULTS], "phone"

    name = normalize_name(text)
    if len(name) < MIN_NAME_LENGTH:
        return Patient.objects.none(), "none"
    found = patients.filter(name_normalized__contains=name)
    return found.order_by("name_normalized")[:MAX_RESULTS], "name"