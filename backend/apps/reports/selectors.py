from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum
from django.utils import timezone

from apps.billing.models import CashierShift, DepositEntry, Receipt, Refund
from apps.billing.pricing import PriceBook
from apps.billing.selectors import collections as billing_collections
from apps.charges.models import PendingCharge
from apps.emergency.models import EmergencyVisit
from apps.emr.models import Encounter
from apps.icu.models import IcuUnit
from apps.ipd.models import Admission, Bed, BedStay, Discharge
from apps.laboratory.critical_models import LabCriticalNotification
from apps.laboratory.critical_selectors import notification_state
from apps.laboratory.order_models import LabOrder, LabOrderedTest
from apps.laboratory.result_models import LabResultSet
from apps.microbiology.models import CultureFinding, HistologyFinding
from apps.ot.models import Operation
from apps.stores.selectors import reorder_alerts, stock_on_hand


def module_blocker(facility) -> str:
    return ""


def daily_census(facility, start_date: date, end_date: date) -> dict:
    opd_visits = (
        Encounter.objects.filter(
            facility=facility,
            encounter_type=Encounter.Type.OPD,
            opened_at__date__gte=start_date,
            opened_at__date__lte=end_date,
        )
        .exclude(status=Encounter.Status.CANCELLED)
        .count()
    )
    er_visits = (
        EmergencyVisit.objects.filter(
            facility=facility,
            arrived_at__date__gte=start_date,
            arrived_at__date__lte=end_date,
        )
        .exclude(status=EmergencyVisit.Status.CANCELLED)
        .count()
    )
    er_currently_open = EmergencyVisit.objects.filter(facility=facility, status=EmergencyVisit.Status.OPEN).count()
    ipd_admissions = (
        Admission.objects.filter(
            facility=facility,
            admitted_at__date__gte=start_date,
            admitted_at__date__lte=end_date,
        )
        .exclude(status=Admission.Status.CANCELLED)
        .count()
    )
    discharges_qs = Discharge.objects.filter(
        facility=facility,
        at__date__gte=start_date,
        at__date__lte=end_date,
    )
    ipd_discharges = discharges_qs.count()
    discharge_by_kind = {
        row["kind"]: row["count"]
        for row in discharges_qs.values("kind").annotate(count=Count("id"))
    }
    ipd_deaths = discharge_by_kind.get(Discharge.Kind.DEATH, 0)
    ipd_current_admitted = Admission.objects.filter(facility=facility, status=Admission.Status.ADMITTED).count()
    beds_qs = Bed.objects.filter(facility=facility, is_active=True)
    beds_total_active = beds_qs.count()
    beds_occupied = beds_qs.filter(status=Bed.Status.OCCUPIED).count()
    ot_qs = Operation.objects.filter(
        facility=facility,
        created_at__date__gte=start_date,
        created_at__date__lte=end_date,
    ).exclude(status=Operation.Status.CANCELLED)
    ot_operations = ot_qs.count()
    ot_completed = Operation.objects.filter(
        facility=facility,
        status=Operation.Status.COMPLETED,
        closed_at__date__gte=start_date,
        closed_at__date__lte=end_date,
    ).count()
    icu_units_active = IcuUnit.objects.filter(facility=facility, ended_at__isnull=True).count()
    icu_current_patients = (
        BedStay.objects.filter(
            facility=facility,
            ended_at__isnull=True,
            admission__status=Admission.Status.ADMITTED,
            bed__room__ward__icu_units__ended_at__isnull=True,
        )
        .values("admission_id")
        .distinct()
        .count()
    )
    return {
        "date_from": start_date.isoformat(),
        "date_to": end_date.isoformat(),
        "opd_visits": opd_visits,
        "er_visits": er_visits,
        "er_currently_open": er_currently_open,
        "ipd_admissions": ipd_admissions,
        "ipd_discharges": ipd_discharges,
        "ipd_discharges_by_kind": discharge_by_kind,
        "ipd_deaths": ipd_deaths,
        "ipd_current_admitted": ipd_current_admitted,
        "beds_occupied": beds_occupied,
        "beds_total_active": beds_total_active,
        "ot_operations": ot_operations,
        "ot_completed": ot_completed,
        "icu_units_active": icu_units_active,
        "icu_current_patients": icu_current_patients,
    }


def collections_summary(facility, start_date: date, end_date: date) -> dict:
    methods = [
        {
            "method": row["method"],
            "received": str(row["received"]),
            "returned": str(row["returned"]),
            "net": str(row["net"]),
        }
        for row in billing_collections(facility, start_date, end_date)
    ]
    shifts_qs = (
        CashierShift.objects.filter(facility=facility)
        .filter(Q(opened_at__date__range=(start_date, end_date)) | Q(status=CashierShift.Status.OPEN))
        .select_related("cashier__staff_profile", "handed_to__staff_profile", "acceptance")
        .order_by("-opened_at")
    )
    shifts = []
    open_count = 0
    closed_count = 0
    total_variance = Decimal("0.00")
    for sh in shifts_qs:
        if sh.status == CashierShift.Status.OPEN:
            open_count += 1
        else:
            closed_count += 1
            if sh.variance is not None:
                total_variance += sh.variance
        acceptance = getattr(sh, "acceptance", None)
        shifts.append(
            {
                "id": str(sh.pk),
                "number": sh.number,
                "counter": sh.counter,
                "cashier_name": getattr(getattr(sh.cashier, "staff_profile", None), "full_name", None) or sh.cashier.username,
                "status": sh.status,
                "opened_at": sh.opened_at.isoformat(),
                "closed_at": sh.closed_at.isoformat() if sh.closed_at else None,
                "opening_cash": str(sh.opening_cash),
                "expected_cash": str(sh.expected_cash) if sh.expected_cash is not None else None,
                "counted_cash": str(sh.counted_cash) if sh.counted_cash is not None else None,
                "variance": str(sh.variance) if sh.variance is not None else None,
                "variance_reason": sh.variance_reason,
                "handed_to_name": (
                    (getattr(getattr(sh.handed_to, "staff_profile", None), "full_name", None) or sh.handed_to.username)
                    if sh.handed_to_id
                    else None
                ),
                "handover_accepted": acceptance is not None,
            }
        )
    refunds_qs = Refund.objects.filter(facility=facility, created_at__date__range=(start_date, end_date))
    refunds = [
        {"status": row["status"], "count": row["count"], "amount": str(row["amount"] or Decimal("0.00"))}
        for row in refunds_qs.values("status").annotate(count=Count("id"), amount=Sum("amount")).order_by("status")
    ]
    deposits_qs = DepositEntry.objects.filter(facility=facility, created_at__date__range=(start_date, end_date))
    deposits = [
        {"kind": row["kind"], "count": row["count"], "amount": str(row["amount"] or Decimal("0.00"))}
        for row in deposits_qs.values("kind").annotate(count=Count("id"), amount=Sum("amount")).order_by("kind")
    ]
    deposit_balance_held = (
        DepositEntry.objects.filter(facility=facility).aggregate(total=Sum("amount"))["total"] or Decimal("0.00")
    )
    receipt_totals = Receipt.objects.filter(
        facility=facility, created_at__date__range=(start_date, end_date)
    ).aggregate(
        payments=Sum("amount", filter=Q(kind=Receipt.Kind.PAYMENT)),
        deposits=Sum("amount", filter=Q(kind=Receipt.Kind.DEPOSIT)),
        refunds=Sum("amount", filter=Q(kind__in=Receipt.OUT)),
    )
    return {
        "date_from": start_date.isoformat(),
        "date_to": end_date.isoformat(),
        "by_method": methods,
        "totals": {
            "payments": str(receipt_totals["payments"] or Decimal("0.00")),
            "deposits": str(receipt_totals["deposits"] or Decimal("0.00")),
            "refunds": str(receipt_totals["refunds"] or Decimal("0.00")),
            "deposit_balance_held": str(deposit_balance_held),
        },
        "shift_summary": {
            "open_count": open_count,
            "closed_count": closed_count,
            "total_variance": str(total_variance),
        },
        "shifts": shifts,
        "refunds": refunds,
        "deposits": deposits,
    }


def unbilled_services_audit(facility, *, older_than_hours: int = 0, visible_patient_ids=None) -> dict:
    qs = (
        PendingCharge.objects.filter(facility=facility, status=PendingCharge.Status.PENDING)
        .select_related("patient")
        .order_by("occurred_at")
    )
    if visible_patient_ids is not None:
        qs = qs.filter(patient_id__in=visible_patient_ids)
    if older_than_hours > 0:
        cutoff = timezone.now() - timedelta(hours=older_than_hours)
        qs = qs.filter(occurred_at__lte=cutoff)

    rows = list(qs)
    patient_ids = {r.patient_id for r in rows}
    discharged_patients = set(
        Admission.objects.filter(
            facility=facility, patient_id__in=patient_ids, status=Admission.Status.DISCHARGED
        ).values_list("patient_id", flat=True)
    )
    closed_er_patients = set(
        EmergencyVisit.objects.filter(
            facility=facility, patient_id__in=patient_ids, status=EmergencyVisit.Status.CLOSED
        ).values_list("patient_id", flat=True)
    )
    closed_opd_encounters = set(
        str(pk)
        for pk in Encounter.objects.filter(
            facility=facility, patient_id__in=patient_ids, status=Encounter.Status.COMPLETED
        ).values_list("pk", flat=True)
    )

    book = PriceBook(facility)
    priced_lines, _ = book.lines(rows)
    now = timezone.now()
    items = []
    unpriced_count = 0
    post_closure_count = 0
    for charge, line in zip(rows, priced_lines):
        unpriced = bool(line["problem"]) or line["unit_price"] is None
        if unpriced:
            unpriced_count += 1
        after_closure = (
            charge.patient_id in discharged_patients
            or charge.patient_id in closed_er_patients
            or (charge.source_module == "emr" and charge.source_id in closed_opd_encounters)
        )
        if after_closure:
            post_closure_count += 1
        age_hours = int((now - charge.occurred_at).total_seconds() // 3600)
        items.append(
            {
                "id": str(charge.pk),
                "patient_id": str(charge.patient_id),
                "patient_uhid": charge.patient.uhid,
                "patient_name": charge.patient.name,
                "service_code": charge.service_code,
                "description": charge.description,
                "source_module": charge.source_module,
                "quantity": str(charge.quantity),
                "unit_price": str(line["unit_price"]) if line["unit_price"] is not None else None,
                "estimated_total": str(line["total"]),
                "is_unpriced": unpriced,
                "price_problem": line["problem"],
                "after_discharge_or_closure": after_closure,
                "occurred_at": charge.occurred_at.isoformat(),
                "age_hours": max(age_hours, 0),
            }
        )
    return {
        "older_than_hours": older_than_hours,
        "summary": {
            "total_pending": len(items),
            "unpriced_count": unpriced_count,
            "after_discharge_or_closure_count": post_closure_count,
        },
        "items": items,
    }


def pending_diagnostics(facility, *, start_date: date | None = None, end_date: date | None = None, visible_patient_ids=None) -> dict:
    authorized_test_ids = LabResultSet.objects.filter(
        ordered_test__order__facility=facility,
        invalidated_by__isnull=True,
        state=LabResultSet.State.AUTHORIZED,
    ).values_list("ordered_test_id", flat=True)
    pending_tests_qs = (
        LabOrderedTest.objects.filter(order__facility=facility)
        .exclude(order__status=LabOrder.Status.CANCELLED)
        .exclude(pk__in=authorized_test_ids)
        .select_related("order", "order__patient", "test_version")
        .order_by("order__requested_at")
    )
    if start_date:
        pending_tests_qs = pending_tests_qs.filter(order__requested_at__date__gte=start_date)
    if end_date:
        pending_tests_qs = pending_tests_qs.filter(order__requested_at__date__lte=end_date)
    if visible_patient_ids is not None:
        pending_tests_qs = pending_tests_qs.filter(order__patient_id__in=visible_patient_ids)

    pending_lab = [
        {
            "ordered_test_id": str(t.pk),
            "accession": t.order.accession,
            "patient_id": str(t.order.patient_id),
            "patient_uhid": t.order.patient.uhid,
            "patient_name": t.order.patient.name,
            "test_name": t.test_version.name,
            "priority": t.order.priority,
            "order_status": t.order.status,
            "requested_at": t.order.requested_at.isoformat(),
        }
        for t in pending_tests_qs[:100]
    ]

    critical_qs = notification_state(
        LabCriticalNotification.objects.filter(facility=facility).select_related("order__patient")
    ).filter(
        status__in=[
            "communication_pending",
            "communication_failed",
            "recipient_unresolved",
            "acknowledgment_pending",
        ]
    )
    if visible_patient_ids is not None:
        critical_qs = critical_qs.filter(order__patient_id__in=visible_patient_ids)
    critical_alerts = [
        {
            "id": str(c.pk),
            "accession": c.order.accession,
            "patient_id": str(c.order.patient_id),
            "patient_uhid": c.order.patient.uhid,
            "patient_name": c.order.patient.name,
            "status": c.status,
            "created_at": c.created_at.isoformat(),
        }
        for c in critical_qs[:100]
    ]

    pending_cultures = (
        CultureFinding.objects.filter(facility=facility)
        .exclude(result_set__state=LabResultSet.State.AUTHORIZED)
        .select_related("result_set__ordered_test__order__patient")
    )
    pending_histology = (
        HistologyFinding.objects.filter(facility=facility)
        .exclude(result_set__state=LabResultSet.State.AUTHORIZED)
        .select_related("result_set__ordered_test__order__patient")
    )
    if visible_patient_ids is not None:
        pending_cultures = pending_cultures.filter(result_set__ordered_test__order__patient_id__in=visible_patient_ids)
        pending_histology = pending_histology.filter(result_set__ordered_test__order__patient_id__in=visible_patient_ids)

    micro_backlog = [
        {
            "id": str(f.pk),
            "kind": "culture",
            "stage": f.stage,
            "accession": f.result_set.ordered_test.order.accession,
            "patient_name": f.result_set.ordered_test.order.patient.name,
            "result_state": f.result_set.state,
            "created_at": f.created_at.isoformat(),
        }
        for f in pending_cultures[:50]
    ] + [
        {
            "id": str(f.pk),
            "kind": "histology",
            "stage": "histology",
            "accession": f.result_set.ordered_test.order.accession,
            "patient_name": f.result_set.ordered_test.order.patient.name,
            "result_state": f.result_set.state,
            "created_at": f.created_at.isoformat(),
        }
        for f in pending_histology[:50]
    ]

    return {
        "summary": {
            "pending_lab_count": pending_tests_qs.count(),
            "pending_critical_count": critical_qs.count(),
            "pending_microbiology_count": pending_cultures.count() + pending_histology.count(),
        },
        "pending_lab": pending_lab,
        "critical_notifications": critical_alerts,
        "microbiology_backlog": micro_backlog,
    }


def stock_alerts(facility) -> dict:
    today = timezone.localdate()
    c30 = (today + timedelta(days=30)).isoformat()
    c60 = (today + timedelta(days=60)).isoformat()
    c90 = (today + timedelta(days=90)).isoformat()
    today_s = today.isoformat()

    expired, d30, d60, d90 = [], [], [], []
    for row in stock_on_hand(facility, include_expired=True):
        exp = row["expiry_date"]
        if not exp or exp > c90:
            continue
        if exp < today_s:
            expired.append(row)
        elif exp <= c30:
            d30.append(row)
        elif exp <= c60:
            d60.append(row)
        else:
            d90.append(row)

    below_reorder = reorder_alerts(facility)
    return {
        "summary": {
            "expired_count": len(expired),
            "expiring_30_count": len(d30),
            "expiring_60_count": len(d60),
            "expiring_90_count": len(d90),
            "below_reorder_count": len(below_reorder),
        },
        "expiry_buckets": {
            "expired": expired,
            "days_0_30": d30,
            "days_31_60": d60,
            "days_61_90": d90,
        },
        "reorder_alerts": below_reorder,
    }


def hmis_metric_counts(facility, start_date: date, end_date: date) -> dict[str, int]:
    census = daily_census(facility, start_date, end_date)
    lab_orders = (
        LabOrder.objects.filter(
            facility=facility,
            requested_at__date__gte=start_date,
            requested_at__date__lte=end_date,
        )
        .exclude(status=LabOrder.Status.CANCELLED)
        .count()
    )
    micro_cultures = CultureFinding.objects.filter(
        facility=facility,
        created_at__date__gte=start_date,
        created_at__date__lte=end_date,
    ).count()
    return {
        "opd_visits": census["opd_visits"],
        "er_visits": census["er_visits"],
        "ipd_admissions": census["ipd_admissions"],
        "ipd_discharges": census["ipd_discharges"],
        "ipd_deaths": census["ipd_deaths"],
        "ot_operations": census["ot_operations"],
        "icu_admissions": census["icu_current_patients"],
        "lab_orders": lab_orders,
        "micro_cultures": micro_cultures,
    }
