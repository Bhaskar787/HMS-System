from django.conf import settings
from django.db.models import Q
from django.utils import timezone

from apps.core.modules import is_module_enabled

from .models import LabTestVersion


def performing_departments(facility):
    prefix = f"{facility.code}:"
    codes = [entry[len(prefix):] for entry in settings.LABORATORY_PERFORMING_DEPARTMENTS
             if entry.startswith(prefix)]
    return facility.departments.filter(is_active=True, is_clinical=True, code__in=codes)


def effective_versions(facility, day=None):
    day = day or timezone.localdate()
    rows = LabTestVersion.objects.filter(
        test__facility=facility, published_at__isnull=False, effective_from__lte=day,
        department__in=performing_departments(facility),
    ).filter(Q(effective_until__isnull=True) | Q(effective_until__gt=day))
    # Without the microbiology module nobody could enter the result, so the test is not on offer.
    return rows if is_module_enabled(facility, "microbiology") else rows.filter(test__specialty="")


def published_versions(facility, department=None):
    queryset = LabTestVersion.objects.filter(test__facility=facility, published_at__isnull=False)
    return queryset.filter(department=department) if department else queryset


def readiness(facility, department=None):
    enabled = is_module_enabled(facility, "laboratory")
    effective = effective_versions(facility)
    if department:
        effective = effective.filter(department=department)
    approved_catalogue = enabled and effective.exists()
    return {
        "state": ("module_disabled" if not enabled else
                  "catalogue_approved" if approved_catalogue else "configuration_available"),
        "operationally_approved": facility.code in settings.LABORATORY_OPERATIONALLY_APPROVED_FACILITIES,
        "clinical_operations_available": False,
    }


def unresolved_orders(*, facility=None, department=None, practitioner=None, patient_ids=None):
    from .models import LabOrder

    rows = LabOrder.objects.exclude(status=LabOrder.Status.CANCELLED)
    if patient_ids is not None:
        rows = rows.filter(patient_id__in=patient_ids)
    if facility is not None:
        rows = rows.filter(facility=facility)
    if department is not None:
        rows = rows.filter(Q(requesting_department=department) | Q(performing_department=department))
    if practitioner is not None:
        rows = rows.filter(ordering_practitioner=practitioner)
    from django.db.models import Exists, F, OuterRef
    from .models import LabReportVersion
    from .publication_selectors import facts
    from .report_services import eligibility
    issued = facts(eligibility(LabReportVersion.objects.filter(report__order_id=OuterRef("pk")))).filter(
        ordinary_eligible=True, was_issued=True, last_issue_id=F("pk"))
    from apps.microbiology.selectors import open_items
    rows = rows.filter(~Exists(issued) | Exists(open_items().filter(order_id=OuterRef("pk"))))
    return [str(key) for key in rows.order_by("pk").values_list("pk", flat=True)]
