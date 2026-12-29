from django.db.models import BooleanField, Case, Exists, OuterRef, Prefetch, Q, Value, When

from .models import LabOrder, LabOrderedTest, LabSpecimen, LabSpecimenAssignment, LabSpecimenEvent, LabSpecimenRequirement

COLLECTABLE = (LabOrder.Status.SUBMITTED, LabOrder.Status.IN_PROGRESS)
TERMINAL_SPECIMENS = (LabSpecimen.Status.REJECTED, LabSpecimen.Status.INVALIDATED)
RECOLLECTION = LabSpecimenEvent.Kind.RECOLLECTION_REQUESTED


def collection_tasks(scope):
    blocked = LabSpecimenAssignment.objects.filter(
        ordered_test_id=OuterRef(OuterRef("pk")), requirement_id=OuterRef("pk"), replacement__isnull=True,
    ).filter(Q(deactivated_by__isnull=True) | ~Q(specimen__events__kind=RECOLLECTION))
    unfulfilled = LabSpecimenRequirement.objects.filter(version_id=OuterRef("test_version_id")).exclude(Exists(blocked))
    items = LabOrderedTest.objects.filter(order_id=OuterRef("pk"), kind=LabOrderedTest.Kind.TEST)
    detail = LabOrderedTest.objects.filter(kind=LabOrderedTest.Kind.TEST).select_related(
        "test_version__test",
    ).prefetch_related(
        "test_version__specimen_requirements",
        Prefetch("specimen_assignments", queryset=LabSpecimenAssignment.objects.filter(
            replacement__isnull=True).annotate(recollection_requested=Exists(
                LabSpecimenEvent.objects.filter(specimen_id=OuterRef("specimen_id"), kind=RECOLLECTION)))),
    )
    return scope.orders().filter(status__in=COLLECTABLE).filter(Exists(items.filter(Exists(unfulfilled)))).select_related(
        "patient",
    ).prefetch_related(Prefetch("items", queryset=detail))


def ready_items():
    accepted = LabSpecimenAssignment.objects.filter(
        ordered_test_id=OuterRef(OuterRef("pk")), requirement_id=OuterRef("pk"),
        deactivated_by__isnull=True, specimen__status=LabSpecimen.Status.ACCEPTED,
    )
    required = LabSpecimenRequirement.objects.filter(version_id=OuterRef("test_version_id"), required=True)
    return LabOrderedTest.objects.select_related("test_version__test").annotate(
        ready_for_testing=Case(
            When(Q(kind=LabOrderedTest.Kind.TEST) & Exists(required) & ~Exists(required.exclude(Exists(accepted))),
                 then=Value(True)), default=Value(False), output_field=BooleanField(),
        ),
    )


def visible_specimens(scope):
    specimens = LabSpecimen.objects.filter(order__in=scope.orders().exclude(status=LabOrder.Status.CANCELLED))
    if scope.collecting:
        specimens = specimens.filter(collection_department=scope.department)
    return specimens.select_related("order__facility").prefetch_related(
        Prefetch("assignments", queryset=LabSpecimenAssignment.objects.select_related("ordered_test", "requirement")),
    )


def scannable_specimens(scope):
    return visible_specimens(scope).exclude(status__in=TERMINAL_SPECIMENS)
