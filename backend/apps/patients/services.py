from django.db import transaction

from apps.core.models import Facility
from apps.core.services import next_number

from .uhid import format_uhid


def generate_uhid(facility: Facility) -> str:
    """UHID numbering is shared by every branch of a facility group, so one
    person never gets two UHIDs. Call inside the transaction that creates
    the patient, so a failed registration does not burn a number."""
    with transaction.atomic():
        number = next_number(scope=facility.group_code, series_type="UHID")
        return format_uhid(facility.group_code, number)
