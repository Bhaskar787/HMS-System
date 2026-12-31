from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.billing import cashdesk
from apps.billing.base import BillingConflict, BillingError, hold_modules, lock_patient
from apps.billing.models import Invoice, Payer
from apps.billing.money import HUNDRED, ZERO, rounded
from apps.billing.selectors import balances as invoice_balances
from apps.core.audit import record_security_event
from apps.core.modules import is_module_enabled
from apps.core.services import next_number
from apps.emr.models import Encounter
from apps.ipd.models import Admission
from apps.stores.services import current_bs_fiscal_year

from .models import (
    ClaimDocument,
    ClaimEvent,
    ClaimLine,
    EligibilityCheck,
    InsuranceClaim,
    InsuranceScheme,
    PatientPolicy,
    PreAuthorisation,
    RemittanceAdvice,
    RemittanceAllocation,
)
from .selectors import policy_cap_summary


class ClaimsError(ValidationError):
    def __str__(self):
        return " ".join(self.messages)


class ClaimsConflict(ClaimsError):
    pass


def _audit(request, user, facility, action, resource_type, resource_id, **metadata):
    record_security_event(
        request=request,
        actor=user,
        facility=facility,
        action=action,
        result="success",
        resource_type=resource_type,
        resource_id=resource_id,
        metadata=metadata,
    )


def _number_for(facility, prefix: str) -> tuple[str, str]:
    year = current_bs_fiscal_year()
    return f"{prefix}/{year}/{next_number(facility.code, prefix, year):05d}", year


def _req(value: str, msg: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise ClaimsError(msg)
    return cleaned


@transaction.atomic
def save_scheme(*, facility, payer_id, code: str, name: str, scheme_type: str, annual_cap=None,
                copay_percent=ZERO, waiting_period_days: int = 0, requires_preauth: bool = False,
                required_documents=None, is_active: bool = True, scheme_id=None, user, request=None) -> InsuranceScheme:
    hold_modules(facility, "claims")
    payer = Payer.objects.filter(pk=payer_id, facility=facility).first()
    if payer is None:
        raise ClaimsError("Select an active payer belonging to this facility.")
    code_s = _req(code, "Scheme code is required.")
    name_s = _req(name, "Scheme name is required.")
    if copay_percent < 0 or copay_percent > 100:
        raise ClaimsError("Co-pay percent must be between 0 and 100.")
    if annual_cap is not None and annual_cap < 0:
        raise ClaimsError("Annual cap cannot be negative.")
    docs = [str(d).strip() for d in (required_documents or []) if str(d).strip()]
    if scheme_id is not None:
        row = InsuranceScheme.objects.select_for_update().filter(pk=scheme_id, facility=facility).first()
        if row is None:
            raise ClaimsError("Insurance scheme not found.")
        row.payer = payer
        row.code = code_s
        row.name = name_s
        row.scheme_type = scheme_type
        row.annual_cap = annual_cap
        row.copay_percent = copay_percent
        row.waiting_period_days = waiting_period_days
        row.requires_preauth = requires_preauth
        row.required_documents = docs
        row.is_active = is_active
        row.save()
    else:
        row = InsuranceScheme.objects.create(
            facility=facility,
            payer=payer,
            code=code_s,
            name=name_s,
            scheme_type=scheme_type,
            annual_cap=annual_cap,
            copay_percent=copay_percent,
            waiting_period_days=waiting_period_days,
            requires_preauth=requires_preauth,
            required_documents=docs,
            is_active=is_active,
            created_by=user,
        )
    _audit(request, user, facility, "claims.scheme.saved", "insurance_scheme", row.pk, code=code_s)
    return row


@transaction.atomic
def enroll_policy(*, facility, patient_id, scheme_id, policy_number: str, member_id: str,
                  valid_from: date, valid_to: date, annual_limit_override=None, is_active: bool = True,
                  notes: str = "", policy_id=None, user, request=None) -> PatientPolicy:
    hold_modules(facility, "claims")
    patient = lock_patient(patient_id)
    scheme = InsuranceScheme.objects.filter(pk=scheme_id, facility=facility, is_active=True).first()
    if scheme is None:
        raise ClaimsError("Choose an active insurance scheme at this facility.")
    if valid_to < valid_from:
        raise ClaimsError("Policy valid_to date cannot be before valid_from.")
    if annual_limit_override is not None and annual_limit_override < 0:
        raise ClaimsError("Annual limit override cannot be negative.")
    pnum = _req(policy_number, "Policy number is required.")
    mid = _req(member_id, "Member ID is required.")
    if policy_id is not None:
        policy = PatientPolicy.objects.select_for_update().filter(pk=policy_id, facility=facility, patient=patient).first()
        if policy is None:
            raise ClaimsError("Patient policy not found.")
        policy.scheme = scheme
        policy.policy_number = pnum
        policy.member_id = mid
        policy.valid_from = valid_from
        policy.valid_to = valid_to
        policy.annual_limit_override = annual_limit_override
        policy.is_active = is_active
        policy.notes = (notes or "").strip()
        policy.save()
    else:
        policy = PatientPolicy.objects.create(
            facility=facility,
            patient=patient,
            scheme=scheme,
            policy_number=pnum,
            member_id=mid,
            valid_from=valid_from,
            valid_to=valid_to,
            annual_limit_override=annual_limit_override,
            is_active=is_active,
            notes=(notes or "").strip(),
            created_by=user,
        )
    _audit(request, user, facility, "claims.policy.enrolled", "patient_policy", policy.pk, scheme=scheme.code)
    return policy


@transaction.atomic
def record_eligibility_check(*, facility, policy_id, source: str = "manual", status_choice: str | None = None,
                             available_balance=None, notes: str = "", user, request=None) -> EligibilityCheck:
    hold_modules(facility, "claims")
    policy = PatientPolicy.objects.select_related("scheme", "patient").filter(pk=policy_id, facility=facility).first()
    if policy is None:
        raise ClaimsError("Patient policy not found.")
    lock_patient(policy.patient_id, new_work=False)
    today = timezone.localdate()
    cap_info = policy_cap_summary(policy)
    if source == EligibilityCheck.Source.SIMULATED:
        in_dates = policy.valid_from <= today <= policy.valid_to
        waited = (today - policy.valid_from).days >= policy.scheme.waiting_period_days
        rem = Decimal(cap_info["remaining_cap"]) if cap_info["remaining_cap"] is not None else None
        has_cap = rem is None or rem > ZERO
        derived_status = (
            EligibilityCheck.Status.ELIGIBLE
            if (policy.is_active and policy.scheme.is_active and in_dates and waited and has_cap)
            else EligibilityCheck.Status.INELIGIBLE
        )
        balance = rem
        note_text = notes.strip() or (
            "Local simulated check passed." if derived_status == EligibilityCheck.Status.ELIGIBLE
            else "Local simulated check failed (inactive, outside validity/waiting window, or cap exhausted)."
        )
    else:
        if status_choice not in EligibilityCheck.Status.values:
            raise ClaimsError("Choose a valid eligibility status.")
        derived_status = status_choice
        balance = available_balance
        note_text = (notes or "").strip()
    row = EligibilityCheck.objects.create(
        facility=facility,
        policy=policy,
        checked_at=timezone.now(),
        status=derived_status,
        source=source,
        available_balance=balance,
        notes=note_text,
        created_by=user,
    )
    _audit(request, user, facility, "claims.eligibility.checked", "eligibility_check", row.pk, status=derived_status)
    return row


def _check_policy_usable(policy: PatientPolicy, today: date):
    if not policy.is_active or not policy.scheme.is_active:
        raise ClaimsError("This policy or insurance scheme is inactive.")
    if not (policy.valid_from <= today <= policy.valid_to):
        raise ClaimsError("This policy is outside its validity dates.")
    if (today - policy.valid_from).days < policy.scheme.waiting_period_days:
        raise ClaimsError(
            f"Waiting period of {policy.scheme.waiting_period_days} days from {policy.valid_from} has not completed."
        )


@transaction.atomic
def request_preauth(*, facility, patient_id, policy_id, requested_amount, diagnosis_summary: str,
                    justification: str, procedure_summary: str = "", admission_id=None, encounter_id=None,
                    user, request=None) -> PreAuthorisation:
    hold_modules(facility, "claims")
    patient = lock_patient(patient_id)
    policy = PatientPolicy.objects.select_for_update().select_related("scheme").filter(
        pk=policy_id, facility=facility, patient=patient
    ).first()
    if policy is None:
        raise ClaimsError("Choose an insurance policy belonging to this patient.")
    _check_policy_usable(policy, timezone.localdate())
    if requested_amount <= ZERO:
        raise ClaimsError("Requested pre-authorisation amount must be greater than zero.")
    admission = None
    if admission_id is not None:
        admission = Admission.objects.filter(pk=admission_id, facility=facility, patient=patient).first()
        if admission is None:
            raise ClaimsError("Admission does not belong to this patient at this facility.")
    encounter = None
    if encounter_id is not None:
        encounter = Encounter.objects.filter(pk=encounter_id, facility=facility, patient=patient).first()
        if encounter is None:
            raise ClaimsError("Encounter does not belong to this patient at this facility.")
    number, fy = _number_for(facility, "PA")
    row = PreAuthorisation.objects.create(
        facility=facility,
        number=number,
        fiscal_year=fy,
        patient=patient,
        policy=policy,
        admission=admission,
        encounter=encounter,
        requested_amount=rounded(requested_amount),
        diagnosis_summary=_req(diagnosis_summary, "Diagnosis summary is required."),
        procedure_summary=(procedure_summary or "").strip(),
        justification=_req(justification, "Clinical justification is required."),
        status=PreAuthorisation.Status.REQUESTED,
        created_by=user,
    )
    _audit(request, user, facility, "claims.preauth.requested", "pre_authorisation", row.pk, number=number)
    return row


@transaction.atomic
def decide_preauth(*, facility, preauth_id, decision: str, approved_amount=None, reference_number: str = "",
                   valid_until=None, decision_note: str = "", user, request=None) -> PreAuthorisation:
    hold_modules(facility, "claims")
    row = PreAuthorisation.objects.select_for_update().filter(pk=preauth_id, facility=facility).first()
    if row is None:
        raise ClaimsError("Pre-authorisation request not found.")
    lock_patient(row.patient_id, new_work=False)
    if row.status != PreAuthorisation.Status.REQUESTED:
        raise ClaimsConflict("This pre-authorisation has already been decided.")
    if decision not in (PreAuthorisation.Status.APPROVED, PreAuthorisation.Status.REJECTED, PreAuthorisation.Status.EXPIRED):
        raise ClaimsError("Decision must be approved, rejected, or expired.")
    if decision == PreAuthorisation.Status.APPROVED:
        amt = row.requested_amount if approved_amount is None else rounded(approved_amount)
        if amt <= ZERO or amt > row.requested_amount:
            raise ClaimsError("Approved amount must be greater than zero and not exceed requested amount.")
        row.approved_amount = amt
        row.reference_number = _req(reference_number, "Payer approval reference number is required.")
        row.valid_until = valid_until
    else:
        row.approved_amount = ZERO if decision == PreAuthorisation.Status.REJECTED else None
        row.decision_note = _req(decision_note, "Provide a reason for rejection or expiry.")
    if decision_note:
        row.decision_note = decision_note.strip()
    row.status = decision
    row.decided_by = user
    row.decided_at = timezone.now()
    row.save()
    _audit(request, user, facility, f"claims.preauth.{decision}", "pre_authorisation", row.pk, number=row.number)
    return row


def _check_cap(policy: PatientPolicy, additional_amount: Decimal, *, exclude_claim_id=None):
    cap_info = policy_cap_summary(policy, exclude_claim_id=exclude_claim_id)
    if cap_info["remaining_cap"] is not None:
        remaining = Decimal(cap_info["remaining_cap"])
        if additional_amount > remaining:
            raise ClaimsError(
                f"Claimed amount {additional_amount} exceeds remaining policy cap ({remaining})."
            )


@transaction.atomic
def create_claim(*, facility, patient_id, policy_id, invoice_ids: list, pre_authorisation_id=None,
                 documents: list[dict] | None = None, user, request=None) -> InsuranceClaim:
    hold_modules(facility, "claims", "billing")
    patient = lock_patient(patient_id)
    policy = PatientPolicy.objects.select_for_update().select_related("scheme").filter(
        pk=policy_id, facility=facility, patient=patient
    ).first()
    if policy is None:
        raise ClaimsError("Choose an insurance policy belonging to this patient.")
    today = timezone.localdate()
    _check_policy_usable(policy, today)
    if not invoice_ids:
        raise ClaimsError("Select at least one finalised invoice to build a claim.")
    unique_ids = list(dict.fromkeys(invoice_ids))
    invoices = list(
        Invoice.objects.select_for_update()
        .filter(pk__in=unique_ids, facility=facility, patient=patient)
        .prefetch_related("lines")
        .order_by("pk")
    )
    if len(invoices) != len(unique_ids):
        raise ClaimsError("All selected invoices must belong to this patient at this facility.")
    if any(inv.status != Invoice.Status.FINALISED for inv in invoices):
        raise ClaimsError("Only finalised invoices can be included in an insurance claim.")
    already_claimed = ClaimLine.objects.filter(
        invoice__in=invoices
    ).exclude(claim__status=InsuranceClaim.Status.REJECTED).values_list("invoice__number", flat=True)
    if already_claimed:
        nums = ", ".join(sorted(set(already_claimed)))
        raise ClaimsConflict(f"Invoice(s) {nums} are already linked to an active claim.")

    preauth = None
    if pre_authorisation_id is not None:
        preauth = PreAuthorisation.objects.select_for_update().filter(
            pk=pre_authorisation_id, facility=facility, patient=patient, policy=policy
        ).first()
        if preauth is None or preauth.status != PreAuthorisation.Status.APPROVED:
            raise ClaimsError("Pre-authorisation must be approved for this patient and policy.")
        if preauth.valid_until and preauth.valid_until < today:
            raise ClaimsError("This pre-authorisation has expired.")
    elif policy.scheme.requires_preauth:
        raise ClaimsError("This insurance scheme requires an approved pre-authorisation.")

    copay_pct = policy.scheme.copay_percent
    line_rows = []
    gross_total = ZERO
    copay_total = ZERO
    claimed_total = ZERO
    for inv in invoices:
        bal = invoice_balances(inv)
        net_billable = max(inv.total - bal["credited"], ZERO)
        if net_billable <= ZERO:
            raise ClaimsError(f"Invoice {inv.number} has no net billable amount after credit notes.")
        copay = rounded(net_billable * copay_pct / HUNDRED)
        claimed = net_billable - copay
        gross_total += net_billable
        copay_total += copay
        claimed_total += claimed
        line_rows.append((inv, net_billable, copay, claimed))

    _check_cap(policy, claimed_total)

    claim = InsuranceClaim.objects.create(
        facility=facility,
        patient=patient,
        policy=policy,
        pre_authorisation=preauth,
        status=InsuranceClaim.Status.DRAFT,
        gross_amount=gross_total,
        copay_amount=copay_total,
        claimed_amount=claimed_total,
        created_by=user,
    )
    ClaimLine.objects.bulk_create([
        ClaimLine(
            tenant=facility.tenant,
            facility=facility,
            claim=claim,
            invoice=inv,
            description=f"Invoice {inv.number}",
            gross_amount=g,
            copay_amount=cp,
            claimed_amount=cl,
            created_by=user,
        )
        for inv, g, cp, cl in line_rows
    ])
    for doc in documents or []:
        ClaimDocument.objects.create(
            facility=facility,
            claim=claim,
            document_type=_req(doc.get("document_type", ""), "Document type is required."),
            title=_req(doc.get("title", ""), "Document title is required."),
            reference=(doc.get("reference") or "").strip(),
            notes=(doc.get("notes") or "").strip(),
            created_by=user,
        )
    ClaimEvent.objects.create(
        facility=facility,
        claim=claim,
        event_type=ClaimEvent.EventType.CREATED,
        amount=claimed_total,
        note=f"Draft built from {len(invoices)} invoice(s).",
        created_by=user,
    )
    _audit(request, user, facility, "claims.claim.created", "insurance_claim", claim.pk, claimed_amount=str(claimed_total))
    return claim


@transaction.atomic
def add_claim_document(*, facility, claim_id, document_type: str, title: str, reference: str = "",
                       notes: str = "", user, request=None) -> ClaimDocument:
    hold_modules(facility, "claims")
    claim = InsuranceClaim.objects.select_for_update().filter(pk=claim_id, facility=facility).first()
    if claim is None:
        raise ClaimsError("Insurance claim not found.")
    lock_patient(claim.patient_id, new_work=False)
    if claim.status not in (InsuranceClaim.Status.DRAFT, InsuranceClaim.Status.APPEALED):
        raise ClaimsConflict("Documents can only be added while a claim is draft or appealed.")
    doc = ClaimDocument.objects.create(
        facility=facility,
        claim=claim,
        document_type=_req(document_type, "Document type is required."),
        title=_req(title, "Document title is required."),
        reference=(reference or "").strip(),
        notes=(notes or "").strip(),
        created_by=user,
    )
    _audit(request, user, facility, "claims.document.added", "claim_document", doc.pk, document_type=doc.document_type)
    return doc


@transaction.atomic
def submit_claim(*, facility, claim_id, note: str = "", user, request=None) -> InsuranceClaim:
    hold_modules(facility, "claims")
    patient_id = InsuranceClaim.objects.filter(pk=claim_id, facility=facility).values_list("patient_id", flat=True).first()
    if patient_id is None:
        raise ClaimsError("Insurance claim not found.")
    lock_patient(patient_id, new_work=False)
    claim = InsuranceClaim.objects.select_for_update().select_related("policy__scheme").filter(pk=claim_id).first()
    policy = PatientPolicy.objects.select_for_update().select_related("scheme").get(pk=claim.policy_id)
    if claim.status not in (InsuranceClaim.Status.DRAFT, InsuranceClaim.Status.APPEALED):
        raise ClaimsConflict("Only draft or appealed claims can be submitted.")
    _check_policy_usable(policy, timezone.localdate())
    required_docs = set(policy.scheme.required_documents or [])
    if required_docs:
        present = set(claim.documents.values_list("document_type", flat=True))
        missing = sorted(required_docs - present)
        if missing:
            raise ClaimsError(f"Missing required scheme document(s): {', '.join(missing)}.")
    _check_cap(policy, claim.claimed_amount, exclude_claim_id=claim.pk)
    is_resubmit = claim.status == InsuranceClaim.Status.APPEALED and bool(claim.number)
    if not claim.number:
        claim.number, claim.fiscal_year = _number_for(facility, "CLM")
    claim.status = InsuranceClaim.Status.SUBMITTED
    claim.submitted_at = timezone.now()
    claim.submitted_by = user
    claim.version += 1
    claim.save()
    ClaimEvent.objects.create(
        facility=facility,
        claim=claim,
        event_type=ClaimEvent.EventType.RESUBMITTED if is_resubmit else ClaimEvent.EventType.SUBMITTED,
        amount=claim.claimed_amount,
        note=(note or "").strip() or (f"Resubmitted {claim.number}." if is_resubmit else f"Submitted {claim.number}."),
        created_by=user,
    )
    _audit(request, user, facility, "claims.claim.submitted", "insurance_claim", claim.pk, number=claim.number)
    return claim


@transaction.atomic
def adjudicate_claim(*, facility, claim_id, decision: str, approved_amount=None, payer_reference: str = "",
                     note: str = "", user, request=None) -> InsuranceClaim:
    hold_modules(facility, "claims")
    claim = InsuranceClaim.objects.select_for_update().filter(pk=claim_id, facility=facility).first()
    if claim is None:
        raise ClaimsError("Insurance claim not found.")
    lock_patient(claim.patient_id, new_work=False)
    if claim.status != InsuranceClaim.Status.SUBMITTED:
        raise ClaimsConflict("Only submitted claims can be adjudicated.")
    if decision not in (
        InsuranceClaim.Status.APPROVED,
        InsuranceClaim.Status.PARTIALLY_APPROVED,
        InsuranceClaim.Status.REJECTED,
    ):
        raise ClaimsError("Decision must be approved, partially_approved, or rejected.")
    if decision == InsuranceClaim.Status.APPROVED:
        app_amt = claim.claimed_amount if approved_amount is None else rounded(approved_amount)
        if app_amt != claim.claimed_amount:
            raise ClaimsError("Full approval must match the claimed amount; use partially_approved otherwise.")
        dis_amt = ZERO
    elif decision == InsuranceClaim.Status.PARTIALLY_APPROVED:
        if approved_amount is None:
            raise ClaimsError("Approved amount is required for partial approval.")
        app_amt = rounded(approved_amount)
        if app_amt <= ZERO or app_amt >= claim.claimed_amount:
            raise ClaimsError("Partially approved amount must be above zero and less than claimed amount.")
        dis_amt = claim.claimed_amount - app_amt
        _req(note, "Provide a reason for partial disallowance.")
    else:
        app_amt = ZERO
        dis_amt = claim.claimed_amount
        _req(note, "Provide a reason for rejection.")
    claim.status = decision
    claim.approved_amount = app_amt
    claim.disallowed_amount = dis_amt
    claim.adjudicated_at = timezone.now()
    claim.adjudicated_by = user
    claim.payer_reference = (payer_reference or "").strip()
    claim.adjudication_note = (note or "").strip()
    claim.version += 1
    claim.save()
    ClaimEvent.objects.create(
        facility=facility,
        claim=claim,
        event_type=decision,
        amount=app_amt,
        note=(note or "").strip(),
        payload={"payer_reference": claim.payer_reference, "disallowed_amount": str(dis_amt)},
        created_by=user,
    )
    _audit(request, user, facility, f"claims.claim.{decision}", "insurance_claim", claim.pk, number=claim.number)
    return claim


@transaction.atomic
def appeal_claim(*, facility, claim_id, note: str, user, request=None) -> InsuranceClaim:
    hold_modules(facility, "claims")
    claim = InsuranceClaim.objects.select_for_update().filter(pk=claim_id, facility=facility).first()
    if claim is None:
        raise ClaimsError("Insurance claim not found.")
    lock_patient(claim.patient_id, new_work=False)
    if claim.status not in (InsuranceClaim.Status.REJECTED, InsuranceClaim.Status.PARTIALLY_APPROVED):
        raise ClaimsConflict("Only rejected or partially approved claims can be appealed.")
    reason = _req(note, "Give a justification for appealing this claim.")
    claim.status = InsuranceClaim.Status.APPEALED
    claim.version += 1
    claim.save()
    ClaimEvent.objects.create(
        facility=facility,
        claim=claim,
        event_type=ClaimEvent.EventType.APPEALED,
        note=reason,
        created_by=user,
    )
    _audit(request, user, facility, "claims.claim.appealed", "insurance_claim", claim.pk, number=claim.number)
    return claim


@transaction.atomic
def record_remittance(*, facility, payer_id, reference_number: str, received_date: date, allocations: list[dict],
                      notes: str = "", user, request=None) -> RemittanceAdvice:
    hold_modules(facility, "claims")
    if is_module_enabled(facility, "billing"):
        hold_modules(facility, "billing")
    payer = Payer.objects.select_for_update().filter(pk=payer_id, facility=facility).first()
    if payer is None:
        raise ClaimsError("Select a payer belonging to this facility.")
    ref = _req(reference_number, "Bank or remittance reference number is required.")
    if not allocations:
        raise ClaimsError("Include at least one claim allocation in the remittance advice.")

    claim_ids = [a["claim_id"] for a in allocations]
    claims_map = {
        c.pk: c
        for c in InsuranceClaim.objects.select_for_update()
        .filter(pk__in=claim_ids, facility=facility, policy__scheme__payer=payer)
        .select_related("patient", "policy__scheme")
        .order_by("pk")
    }
    if len(claims_map) != len(set(claim_ids)):
        raise ClaimsError("Every claim in the remittance must belong to this facility and payer.")

    # Lock patients in consistent order before touching billing invoices
    for pid in sorted({c.patient_id for c in claims_map.values()}):
        lock_patient(pid, new_work=False)

    advice_number, fy = _number_for(facility, "REM")
    total_settled = ZERO
    total_disallowed = ZERO
    total_tds = ZERO
    total_net = ZERO
    parsed_allocs = []

    for item in allocations:
        claim = claims_map[item["claim_id"]]
        if claim.status not in (InsuranceClaim.Status.APPROVED, InsuranceClaim.Status.PARTIALLY_APPROVED):
            raise ClaimsConflict(f"Claim {claim.number} must be approved or partially approved before remittance.")
        settled = rounded(item["settled_amount"])
        disallowed = rounded(item.get("disallowed_amount") or ZERO)
        tds = rounded(item.get("tds_withheld") or ZERO)
        if settled <= ZERO or disallowed < ZERO or tds < ZERO:
            raise ClaimsError("Settled amount must be positive; deductions and TDS cannot be negative.")
        net = settled - disallowed - tds
        if net < ZERO:
            raise ClaimsError("Deductions plus TDS cannot exceed settled amount.")
        remaining_claim = claim.approved_amount - claim.remitted_amount
        if settled > remaining_claim:
            raise ClaimsConflict(f"Settled amount {settled} exceeds remaining approved balance {remaining_claim} on {claim.number}.")

        inv = None
        if item.get("invoice_id"):
            inv = Invoice.objects.select_for_update().filter(
                pk=item["invoice_id"], facility=facility, claim_lines__claim=claim
            ).first()
        else:
            line = claim.lines.select_related("invoice").first()
            inv = Invoice.objects.select_for_update().filter(pk=line.invoice_id).first() if line else None
        if inv is None:
            raise ClaimsError(f"Select an invoice covered by claim {claim.number}.")

        total_settled += settled
        total_disallowed += disallowed
        total_tds += tds
        total_net += net
        parsed_allocs.append((claim, inv, settled, disallowed, tds, net))

    advice = RemittanceAdvice.objects.create(
        facility=facility,
        advice_number=advice_number,
        fiscal_year=fy,
        payer=payer,
        reference_number=ref,
        received_date=received_date,
        gross_settled=total_settled,
        disallowed_amount=total_disallowed,
        tds_withheld=total_tds,
        net_received=total_net,
        notes=(notes or "").strip(),
        created_by=user,
    )

    billing_on = is_module_enabled(facility, "billing")
    for idx, (claim, inv, settled, disallowed, tds, net) in enumerate(parsed_allocs):
        receipt = None
        if billing_on and net > ZERO:
            due = invoice_balances(inv)["balance"]
            apply_amt = min(net, max(due, ZERO))
            if apply_amt > ZERO:
                try:
                    receipt, _ = cashdesk.take_payment(
                        facility=facility,
                        invoice_id=inv.pk,
                        tenders=[{"method": "bank", "amount": apply_amt, "reference": f"{advice_number}/{ref}"}],
                        key=f"remit-{advice.pk}-{idx}",
                        user=user,
                        payer_id=payer.pk,
                        at_counter=False,
                        note=f"Claim remittance {advice_number}",
                        request=request,
                    )
                except (BillingError, BillingConflict) as exc:
                    raise ClaimsError(str(exc)) from exc

        RemittanceAllocation.objects.create(
            facility=facility,
            remittance=advice,
            claim=claim,
            invoice=inv,
            settled_amount=settled,
            disallowed_amount=disallowed,
            tds_withheld=tds,
            net_amount=net,
            billing_receipt=receipt,
            created_by=user,
        )
        claim.remitted_amount += settled
        claim.disallowed_amount += disallowed
        if claim.remitted_amount >= claim.approved_amount:
            claim.status = InsuranceClaim.Status.SETTLED
        claim.version += 1
        claim.save()
        ClaimEvent.objects.create(
            facility=facility,
            claim=claim,
            event_type=ClaimEvent.EventType.REMITTED,
            amount=net,
            note=f"Remittance {advice_number}: settled {settled}, TDS {tds}, disallowed {disallowed}, net {net}.",
            payload={"advice_number": advice_number, "tds_withheld": str(tds)},
            created_by=user,
        )

    _audit(request, user, facility, "claims.remittance.recorded", "remittance_advice", advice.pk, number=advice_number, net=str(total_net))
    return advice
