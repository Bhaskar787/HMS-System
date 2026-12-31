"""Build the private report snapshot from exact sealed source records."""
from django.db.models import F, Prefetch
from django.utils import timezone

from apps.identity.models import StaffProfile

from apps.microbiology.selectors import specialist_snapshot

from .critical_selectors import notification_state
from .models import LabCriticalNotification, LabObservation, LabObservationSample, LabResultSet, LabSpecimenEvent
from .review_selectors import review_facts

TEMPLATE = "carepoint-lab-v1"


def stamp(value):
    return timezone.localtime(value).isoformat(timespec="seconds") if value else None


def header(order, report, number, prepared_at):
    return {
        "facility": order.facility.name, "facility_code": order.facility.code,
        "patient": order.patient.name, "uhid": order.patient.uhid,
        "department": order.performing_department.name, "accession": order.accession, "report": report.number,
        "version": number, "ordered_by": order.ordering_practitioner.staff.full_name,
        "prepared_at": stamp(prepared_at), "template": TEMPLATE,
    }


def candidates(order, actor_id):
    rows = LabResultSet.objects.filter(ordered_test__order=order, state=LabResultSet.State.AUTHORIZED)
    rows = review_facts(rows, actor_id).filter(integrity=True, has_missing_reference=False,
                                             has_ambiguous_reference=False, has_unavailable_observation=False)
    observations = LabObservation.objects.filter(generation=F("result_set__revision")).select_related(
        "parameter", "unit", "reference_rule",
    ).prefetch_related("sample_links")
    sample_links = LabObservationSample.objects.filter(observation__isnull=True).select_related(
        "assignment__specimen", "assignment__requirement",
    ).prefetch_related(
        Prefetch("assignment__specimen__events",
                 queryset=LabSpecimenEvent.objects.filter(kind=LabSpecimenEvent.Kind.RECEIVED), to_attr="receipt_events")
    )
    return rows.select_related("test_version__category", "test_version__test", "ordered_test__parent__test_version").prefetch_related(
        Prefetch("observations", queryset=observations),
        Prefetch("sample_links", queryset=sample_links, to_attr="pinned_samples"),
        "review_decisions", Prefetch("critical_notifications", queryset=notification_state(
            LabCriticalNotification.objects.all(),
        ), to_attr="critical_at_preparation"),
    )


def _reference(rule):
    if rule is None:
        return None
    return {
        "id": str(rule.pk), "label": rule.provenance, "lower": str(rule.lower) if rule.lower is not None else None,
        "upper": str(rule.upper) if rule.upper is not None else None, "lower_inclusive": rule.lower_inclusive,
        "upper_inclusive": rule.upper_inclusive, "codes": rule.coded_values,
    }


def _result_value(row):
    return {
        "decimal": row.numeric_literal,
        "coded": row.coded_value,
        "text": row.text_value,
    }[row.value_type]


def manifest_rows(order, actor_id):
    rows = list(candidates(order, actor_id).order_by("ordered_test__position", "id"))
    needed = set(order.items.filter(kind="test").values_list("pk", flat=True))
    if not rows or {r.ordered_test_id for r in rows} != needed:
        return []
    actors = {actor_id for row in rows for actor_id in (
        row.entered_by_id, row.submitted_by_id, *(decision.reviewer_id for decision in row.review_decisions.all()),
        *(observation.created_by_id for observation in row.observations.all()),
    )}
    names = dict(StaffProfile.objects.filter(user_id__in=actors).values_list("user_id", "full_name"))

    entries = []
    for row in rows:
        reviews = {decision.action: decision for decision in row.review_decisions.all()}
        verify, authorize = reviews.get("verify"), reviews.get("authorize")
        if not verify or not authorize or verify.sealed_revision != row.revision or authorize.sealed_revision != row.revision:
            return []
        critical = {n.observation_id: n for n in row.critical_at_preparation}
        observations = []
        for obs in row.observations.all():
            notification = critical.get(obs.pk)
            observations.append({
                "id": str(obs.pk), "parameter_id": str(obs.parameter_id), "parameter": obs.parameter.name,
                "type": obs.value_type, "value": _result_value(obs), "unit": obs.unit.symbol if obs.unit else "",
                "unit_id": str(obs.unit_id) if obs.unit_id else None,
                "assignment_ids": [str(link.assignment_id) for link in obs.sample_links.all()],
                "reference": _reference(obs.reference_rule), "recorded_by": names.get(obs.created_by_id, "Staff"),
                "critical_id": str(notification.pk) if notification else None,
                "critical_status": notification.status if notification else "assessment_not_recorded",
                "flag": "Configured critical rule matched" if notification and notification.assessment == "critical_matched" else "",
            })
        samples = []
        for link in row.pinned_samples:
            sample = link.assignment.specimen
            samples.append({
                "assignment_id": str(link.assignment_id), "specimen_id": str(sample.pk),
                "requirement_id": str(link.assignment.requirement_id), "type": sample.specimen_type,
                "collected": stamp(sample.collected_at),
                "received": stamp(sample.receipt_events[0].occurred_at) if sample.receipt_events else None,
            })
        parent = row.ordered_test.parent
        entries.append((row, verify, authorize, {
            "test": row.test_version.name, "category": row.test_version.category.name,
            "catalogue_version_id": str(row.test_version_id), "catalogue_version": row.test_version.number,
            "panel": parent.test_version.name if parent else None, "result_number": row.number, "sealed_revision": row.revision,
            "entered_by": names.get(row.entered_by_id, "Staff"), "submitted_at": stamp(row.submitted_at),
            "verified_by": names.get(verify.reviewer_id, "Staff"), "verified_at": stamp(verify.created_at),
            "authorized_by": names.get(authorize.reviewer_id, "Staff"), "authorized_at": stamp(authorize.created_at),
            "samples": samples, "observations": observations,
            **({"specialist": specialist_snapshot(row)} if row.test_version.test.specialty else {}),
        }))
    return entries
