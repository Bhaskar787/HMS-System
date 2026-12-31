from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.db.models import Q, Sum
from django.utils import timezone

from apps.billing.models import Payer
from apps.billing.selectors import receivables as billing_receivables
from apps.patients.models import Patient
from apps.patients.selectors import authorized_patients

from .models import InsuranceClaim, PatientPolicy, PreAuthorisation

ZERO = Decimal("0.00")


def visible_patients_filter(request, facility, codes) -> Q:
    seen = Q(pk__in=[])
    for code in codes:
        seen |= Q(pk__in=authorized_patients(request, facility, (code,)).values("pk"))
    current = Patient.objects.filter(seen).values("pk")
    return Q(patient__in=current) | Q(patient__merged_into__in=current)


def policy_cap_summary(policy: PatientPolicy, *, exclude_claim_id=None) -> dict:
    cap = policy.annual_limit_override if policy.annual_limit_override is not None else policy.scheme.annual_cap
    qs = InsuranceClaim.objects.filter(policy=policy).exclude(status=InsuranceClaim.Status.REJECTED)
    if exclude_claim_id is not None:
        qs = qs.exclude(pk=exclude_claim_id)
    utilized = ZERO
    for status_val, claimed, approved in qs.values_list("status", "claimed_amount", "approved_amount"):
        if status_val in (
            InsuranceClaim.Status.APPROVED,
            InsuranceClaim.Status.PARTIALLY_APPROVED,
            InsuranceClaim.Status.SETTLED,
        ):
            utilized += approved
        else:
            utilized += claimed
    remaining = max(cap - utilized, ZERO) if cap is not None else None
    return {
        "effective_cap": str(cap) if cap is not None else None,
        "utilized_amount": str(utilized),
        "remaining_cap": str(remaining) if remaining is not None else None,
    }


def payer_ar_ageing(facility, *, as_of: date | None = None) -> dict:
    """Payer AR ageing buckets (0-30, 31-60, 61-90, 90+ days) across open claims and payer credit invoices."""
    today = as_of or timezone.localdate()
    buckets_template = lambda: {
        "0_30": ZERO,
        "31_60": ZERO,
        "61_90": ZERO,
        "90_plus": ZERO,
        "total": ZERO,
    }
    by_payer: dict[str, dict] = {}

    def ensure_payer(payer: Payer):
        key = str(payer.pk)
        if key not in by_payer:
            by_payer[key] = {
                "payer_id": key,
                "payer_code": payer.code,
                "payer_name": payer.name,
                "payer_kind": payer.kind,
                "claim_count": 0,
                **buckets_template(),
            }
        return by_payer[key]

    def bucket_for(age_days: int) -> str:
        if age_days <= 30:
            return "0_30"
        if age_days <= 60:
            return "31_60"
        if age_days <= 90:
            return "61_90"
        return "90_plus"

    open_claims = (
        InsuranceClaim.objects.filter(facility=facility, status__in=InsuranceClaim.RECEIVABLE)
        .select_related("policy__scheme__payer")
    )
    claimed_invoice_ids = set()
    for claim in open_claims:
        payer = claim.policy.scheme.payer
        row = ensure_payer(payer)
        expected = (
            claim.approved_amount
            if claim.status in (InsuranceClaim.Status.APPROVED, InsuranceClaim.Status.PARTIALLY_APPROVED)
            else claim.claimed_amount
        )
        outstanding = max(expected - claim.remitted_amount, ZERO)
        if outstanding <= ZERO:
            continue
        ref_date = (claim.submitted_at or claim.created_at).date()
        age = max((today - ref_date).days, 0)
        b = bucket_for(age)
        row[b] += outstanding
        row["total"] += outstanding
        row["claim_count"] += 1
        claimed_invoice_ids.update(claim.lines.values_list("invoice_id", flat=True))

    # Also include credit-approved / payer-billed invoices not covered by an active claim above
    for inv in billing_receivables(facility):
        if inv.payer_id is None or inv.pk in claimed_invoice_ids:
            continue
        outstanding = max(inv.balance, ZERO)
        if outstanding <= ZERO:
            continue
        row = ensure_payer(inv.payer)
        ref_date = (inv.finalised_at or inv.created_at).date()
        age = max((today - ref_date).days, 0)
        b = bucket_for(age)
        row[b] += outstanding
        row["total"] += outstanding

    payers_out = []
    totals = buckets_template()
    for entry in sorted(by_payer.values(), key=lambda x: x["payer_name"]):
        for k in ("0_30", "31_60", "61_90", "90_plus", "total"):
            totals[k] += entry[k]
            entry[k] = str(entry[k])
        payers_out.append(entry)

    return {
        "as_of": today.isoformat(),
        "totals": {k: str(v) for k, v in totals.items()},
        "payers": payers_out,
    }


def module_blocker(facility) -> str:
    open_preauths = PreAuthorisation.objects.filter(facility=facility, status__in=PreAuthorisation.OPEN).count()
    open_claims = InsuranceClaim.objects.filter(facility=facility, status__in=InsuranceClaim.OPEN).count()
    if open_preauths or open_claims:
        return f"Claims cannot be disabled while {open_preauths} pre-authorisations and {open_claims} claims are open."
    return ""


def merge_rows(patient_ids) -> dict:
    return {
        "active_insurance_policies": list(
            PatientPolicy.objects.select_for_update(nowait=True)
            .filter(patient_id__in=patient_ids, is_active=True)
            .order_by("pk")
            .values("id", "policy_number")
        ),
        "open_pre_authorisations": list(
            PreAuthorisation.objects.select_for_update(nowait=True)
            .filter(patient_id__in=patient_ids, status__in=PreAuthorisation.OPEN)
            .order_by("pk")
            .values("id", "status")
        ),
        "open_insurance_claims": list(
            InsuranceClaim.objects.select_for_update(nowait=True)
            .filter(patient_id__in=patient_ids, status__in=InsuranceClaim.OPEN)
            .order_by("pk")
            .values("id", "status")
        ),
    }


def merge_blockers(rows) -> list[str]:
    messages = {
        "active_insurance_policies": "An active insurance policy exists. Deactivate or close it first.",
        "open_pre_authorisations": "An open insurance pre-authorisation exists. Decide or close it first.",
        "open_insurance_claims": "An open insurance claim exists. Settle or close it first.",
    }
    return [message for name, message in messages.items() if rows.get(name)]
