"""Scoped bench queues and derived workflow states."""
from django.db.models import Case, CharField, Exists, F, OuterRef, Prefetch, Q, Subquery, Value, When

from .models import (
    LabObservation, LabObservationSample, LabOrder, LabOrderedTest, LabResultSet, LabSpecimen,
    LabSpecimenAssignment, LabSpecimenEvent, LabSpecimenRequirement,
)
from .specimen_selectors import ready_items

WORKFLOW_STATES = (
    "awaiting_collection", "awaiting_receipt", "awaiting_specimen_acceptance", "recollection_required",
    "ready_for_testing", "result_entry_in_progress", "submitted_for_verification", "independently_verified",
    "clinically_authorized", "returned_for_correction",
)
RESULT_STATES = ("none", *LabResultSet.State.values, "invalidated")


def bench_items(scope):
    return LabOrderedTest.objects.filter(
        kind=LabOrderedTest.Kind.TEST, order__in=scope.orders().exclude(status=LabOrder.Status.CANCELLED),
    )


def worklist(scope, filters):
    slots = LabSpecimenRequirement.objects.filter(version_id=OuterRef("test_version_id"), required=True)
    assignments = LabSpecimenAssignment.objects.filter(
        ordered_test_id=OuterRef(OuterRef("pk")), requirement_id=OuterRef("pk"), replacement__isnull=True)
    current = assignments.filter(deactivated_by__isnull=True)
    results = LabResultSet.objects.filter(ordered_test_id=OuterRef("pk")).annotate(
        status_for_worklist=Case(When(invalidated_by__isnull=False, then=Value("invalidated")), default=F("state")),
    ).order_by("-number")
    rows = ready_items().filter(pk__in=bench_items(scope)).select_related(
        "order", "test_version__category", "test_version__test",
    ).annotate(
        result_status=Case(
            When(Exists(results), then=Subquery(results.values("status_for_worklist")[:1])),
            default=Value("none"), output_field=CharField(),
        ),
        workflow_status=Case(
            When(Exists(slots.filter(Exists(assignments.filter(deactivated_by__isnull=False)))),
                 then=Value("recollection_required")),
            When(Exists(slots.exclude(Exists(current))), then=Value("awaiting_collection")),
            When(Exists(slots.filter(Exists(current.filter(specimen__status=LabSpecimen.Status.COLLECTED)))),
                 then=Value("awaiting_receipt")),
            When(Q(ready_for_testing=False), then=Value("awaiting_specimen_acceptance")),
            When(result_status=LabResultSet.State.SUBMITTED, then=Value("submitted_for_verification")),
            When(result_status=LabResultSet.State.WORKING, then=Value("result_entry_in_progress")),
            When(result_status=LabResultSet.State.VERIFIED, then=Value("independently_verified")),
            When(result_status=LabResultSet.State.AUTHORIZED, then=Value("clinically_authorized")),
            When(result_status=LabResultSet.State.RETURNED, then=Value("returned_for_correction")),
            default=Value("ready_for_testing"), output_field=CharField(),
        ),
    )
    fields = {
        "accession": "order__accession", "performing_department_id": "order__performing_department_id",
        "test_id": "test_version__test_id", "category_id": "test_version__category_id",
        "priority": "order__priority", "ready_for_testing": "ready_for_testing",
        "assigned_to_id": "assigned_to_id", "workflow_status": "workflow_status", "result_status": "result_status",
    }
    rows = rows.filter(**{fields[name]: filters[name] for name in fields.keys() & filters.keys()})
    current_samples = LabSpecimenAssignment.objects.filter(ordered_test_id=OuterRef("pk"), deactivated_by__isnull=True)
    if "collection_date" in filters:
        rows = rows.filter(Exists(current_samples.filter(specimen__collected_at__date=filters["collection_date"])))
    if "receipt_date" in filters:
        rows = rows.filter(Exists(current_samples.filter(specimen__events__kind=LabSpecimenEvent.Kind.RECEIVED,
                                                         specimen__events__occurred_at__date=filters["receipt_date"])))
    if "item_id" in filters:
        rows = rows.filter(pk=filters["item_id"])
    return rows.order_by("-order__priority", "order__requested_at", "id")


def details(rows):
    samples = LabSpecimenAssignment.objects.filter(
        deactivated_by__isnull=True, specimen__status=LabSpecimen.Status.ACCEPTED,
    ).select_related("specimen", "requirement")
    return rows.prefetch_related("test_version__parameters",
                                Prefetch("specimen_assignments", queryset=samples, to_attr="bench_samples"))


def result_history(rows):
    samples = LabObservationSample.objects.select_related("assignment__specimen", "assignment__requirement")
    observations = LabObservation.objects.filter(generation=F("result_set__revision")).prefetch_related(
        Prefetch("sample_links", queryset=samples),
    )
    return rows.prefetch_related(
        Prefetch("sample_links", queryset=samples.filter(observation__isnull=True), to_attr="bench_samples"),
        Prefetch("observations", queryset=observations, to_attr="bench_observations"),
    )
