"""Read-only questions about money, for this app and for claims, finance and reports."""
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import DecimalField, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.charges.models import PendingCharge
from apps.core.modules import is_module_enabled
from apps.identity.access import resolve_group_permission_codes
from apps.identity.models import RoleAssignment
from apps.patients.models import Patient
from apps.patients.selectors import authorized_patients

from . import money
from .models import CashierShift, CreditApproval, CreditNote, DepositEntry, Invoice, InvoiceLine, Receipt, ReceiptTender, Refund

AMOUNT = DecimalField(max_digits=14, decimal_places=2)


# ---------------------------------------------------------------- what is owed

def _sum(rows, field="total"):
    """A subquery that adds up `field` per invoice."""
    return Coalesce(Subquery(rows.filter(invoice=OuterRef("pk")).order_by().values("invoice").annotate(x=Sum(field)).values("x"),
                             output_field=AMOUNT), Value(money.ZERO), output_field=AMOUNT)


def with_balances(invoices):
    """Adds `credited`, `paid` and `balance` (above zero: still due; below: to give back), and
    `credit_approved`, the part someone agreed may be paid later."""
    return invoices.annotate(
        credited=_sum(CreditNote.objects.all()), _received=_sum(Receipt.objects.filter(kind=Receipt.Kind.PAYMENT), "to_invoice"),
        _returned=_sum(Receipt.objects.filter(kind=Receipt.Kind.REFUND), "to_invoice"),
        _from_deposit=_sum(DepositEntry.objects.all(), "amount"),
        credit_approved=Coalesce(Subquery(
            CreditApproval.objects.filter(invoice=OuterRef("pk")).order_by("-created_at").values("amount")[:1], output_field=AMOUNT),
            Value(money.ZERO), output_field=AMOUNT),
    ).annotate(paid=F("_received") - F("_returned") - F("_from_deposit")).annotate(balance=F("total") - F("credited") - F("paid"))


def balances(invoice) -> dict:
    return with_balances(Invoice.objects.filter(pk=invoice.pk)).values("credited", "paid", "balance", "credit_approved").get()


def issued(facility):
    return Invoice.objects.filter(facility=facility, status=Invoice.Status.FINALISED)


def _reserved(**filters) -> Decimal:
    return Refund.objects.filter(status__in=Refund.OPEN, **filters).aggregate(x=Sum("amount"))["x"] or money.ZERO


def refundable(invoice) -> Decimal:
    """Overpaid and not yet promised to a refund."""
    return max(-balances(invoice)["balance"] - _reserved(invoice=invoice), money.ZERO)


def deposit_balance(facility, patient_id) -> Decimal:
    return DepositEntry.objects.filter(facility=facility, patient_id=patient_id).aggregate(x=Sum("amount"))["x"] or money.ZERO


def deposit_available(facility, patient_id) -> Decimal:
    return max(deposit_balance(facility, patient_id) - _reserved(facility=facility, patient_id=patient_id, invoice__isnull=True), money.ZERO)


# ---------------------------------------------------------------- who may see whom

def visible_patients(request, facility, codes) -> Q:
    """Patients the caller may see under the shared privacy rules, with any of these billing
    permissions. Old bills of a merged record stay reachable through the surviving patient."""
    seen = Q(pk__in=[])
    for code in codes:
        seen |= Q(pk__in=authorized_patients(request, facility, (code,)).values("pk"))
    current = Patient.objects.filter(seen).values("pk")
    return Q(patient__in=current) | Q(patient__merged_into__in=current)


# ---------------------------------------------------------------- waiting charges

def _episodes(admissions) -> list[tuple]:
    """(admission, from, until) per stay. It starts with the emergency or OPD visit the patient
    was admitted from, and lasts until the gate pass, so take-home medicines still count."""
    rows = []
    for row in admissions:
        starts = [row.admitted_at]
        if row.admission_request_id:
            starts.append(row.admission_request.visit.arrived_at)
        if row.opd_encounter_id:
            starts.append(row.opd_encounter.opened_at)
        gate_pass, left = getattr(row, "gate_pass", None), getattr(row, "discharge", None)
        until = gate_pass.created_at if gate_pass else row.closed_at if left and left.kind == "absconded" else None
        rows.append((row, min(starts), until))
    return sorted(rows, key=lambda item: item[1], reverse=True)


def _admission_of(charge, episodes):
    for admission, start, until in episodes:
        if charge.source_module == "ipd" and charge.source_id == str(admission.pk):
            return admission.pk
    return next((admission.pk for admission, start, until in episodes
                 if start <= charge.occurred_at and (until is None or charge.occurred_at <= until)), None)


def grouped_charges(facility, patient_ids) -> dict:
    """(patient id, admission id or None) -> waiting charges in time order."""
    from apps.ipd.models import Admission
    episodes, groups = defaultdict(list), defaultdict(list)
    for item in _episodes(Admission.objects.filter(facility=facility, patient_id__in=patient_ids).exclude(status="cancelled")
                          .select_related("admission_request__visit", "opd_encounter", "gate_pass", "discharge")):
        episodes[item[0].patient_id].append(item)
    for charge in PendingCharge.objects.filter(
            facility=facility, patient_id__in=patient_ids, status=PendingCharge.Status.PENDING).select_related("invoice_line__invoice"):
        groups[charge.patient_id, _admission_of(charge, episodes[charge.patient_id])].append(charge)
    return groups


def waiting_charges(facility, patient_id, admission=None) -> list[PendingCharge]:
    """What is not billed yet for an outpatient, or for one admission."""
    return grouped_charges(facility, [patient_id])[patient_id, admission.pk if admission else None]


# ---------------------------------------------------------------- inpatients

@dataclass(frozen=True)
class Settlement:
    """The answer the gate pass waits for. `basis` is paid, credit, exception, or empty when the
    patient may not leave yet. With billing switched off only the exception exists."""

    basis: str
    unbilled: int = 0
    due: Decimal = money.ZERO
    credit: Decimal = money.ZERO

    @property
    def is_clear(self) -> bool:
        return bool(self.basis)


def settlements(facility, admissions) -> dict:
    """admission id -> Settlement."""
    from apps.core.modules import is_module_enabled
    admissions = list(admissions)
    approved = {row.pk for row in admissions if getattr(row, "clearance", None) is not None}
    if not is_module_enabled(facility, "billing"):
        return {row.pk: Settlement("exception" if row.pk in approved else "") for row in admissions}
    waiting, bills = grouped_charges(facility, {row.patient_id for row in admissions}), defaultdict(list)
    for bill in with_balances(issued(facility).filter(admission__in=admissions)):
        bills[bill.admission_id].append(bill)
    answers = {}
    for row in admissions:
        unbilled = len(waiting[row.patient_id, row.pk])
        due = sum((max(bill.balance, money.ZERO) for bill in bills[row.pk]), money.ZERO)
        credit = sum((min(max(bill.balance, money.ZERO), bill.credit_approved) for bill in bills[row.pk]), money.ZERO)
        basis = "exception" if row.pk in approved else "" if unbilled or due > credit else "credit" if due else "paid"
        answers[row.pk] = Settlement(basis, unbilled, due, credit)
    return answers


def folios(facility, admissions, book=None) -> list[dict]:
    """Running cost of each stay: billed, waiting, and bed time so far, against the deposit.
    `left` is the deposit after everything known; items without a price are counted, not guessed."""
    from apps.ipd.discharge import bed_time_left
    from apps.ipd.models import Admission
    from .pricing import PriceBook
    book, admissions = book or PriceBook(facility), list(admissions)
    patients = {row.patient_id for row in admissions}
    waiting, bills = grouped_charges(facility, patients), defaultdict(list)
    for bill in with_balances(issued(facility).filter(admission__in=admissions)):
        bills[bill.admission_id].append(bill)
    held = dict(DepositEntry.objects.filter(facility=facility, patient_id__in=patients).order_by().values("patient_id")
                .annotate(x=Sum("amount")).values_list("patient_id", "x"))
    level, now, rows = book.settings.low_deposit_level if book.settings else None, timezone.now(), []
    for row in admissions:
        charges = list(waiting[row.patient_id, row.pk])
        if row.status == Admission.Status.ADMITTED:
            charges += bed_time_left(row, now)
        lines, totals = book.lines(charges)
        due = sum((bill.balance for bill in bills[row.pk]), money.ZERO)
        deposit = held.get(row.patient_id, money.ZERO)
        left = deposit - due - totals["total"]
        rows.append({
            "admission": row, "lines": lines, "unbilled": totals["total"], "unpriced": sum(bool(line["problem"]) for line in lines),
            "billed": sum((bill.total - bill.credited for bill in bills[row.pk]), money.ZERO), "due": due, "deposit": deposit,
            "left": left, "is_low": level is not None and left < level})
    return rows


# ---------------------------------------------------------------- cashier

def shift_totals(shift) -> dict:
    out = Q(kind__in=Receipt.OUT)
    cash = Receipt.objects.filter(shift=shift).aggregate(cash_in=Sum("cash", filter=~out), cash_out=Sum("cash", filter=out))
    cash = {name: value or money.ZERO for name, value in cash.items()}
    return {**cash, "expected_cash": shift.opening_cash + cash["cash_in"] - cash["cash_out"], "methods": _by_method(Receipt.objects.filter(shift=shift))}


def _by_method(receipts) -> list[dict]:
    out = Q(receipt__kind__in=Receipt.OUT)
    rows = ReceiptTender.objects.filter(receipt__in=receipts).order_by("method").values("method").annotate(
        received=Coalesce(Sum("amount", filter=~out), Value(money.ZERO), output_field=AMOUNT),
        returned=Coalesce(Sum("amount", filter=out), Value(money.ZERO), output_field=AMOUNT))
    return [{**row, "net": row["received"] - row["returned"]} for row in rows]


def handover_people(facility):
    """Active staff who may hold cash here: cashiers and supervisors."""
    today = timezone.localdate()
    assignments = RoleAssignment.objects.filter(
        facility=facility, revoked_at__isnull=True, valid_from__lte=today).filter(Q(valid_to__isnull=True) | Q(valid_to__gte=today))
    groups = [pk for pk in assignments.values_list("group_id", flat=True).distinct()
              if resolve_group_permission_codes([pk], tenant_id=facility.tenant_id) & {"cashier.write", "cashier.oversee"}]
    return get_user_model().objects.filter(
        is_active=True, pk__in=assignments.filter(group_id__in=groups).values("user_id")).select_related("staff_profile").order_by("username")


# ---------------------------------------------------------------- for claims, finance and reports

def receivables(facility):
    """Issued invoices with money still due, oldest first. `payer`, `credit_approved` and
    `finalised_at` give the debtor and its age."""
    return with_balances(issued(facility)).filter(balance__gt=0).select_related("payer", "patient").order_by("finalised_at")


def _between(field, start, end):
    return {f"{field}__date__gte": start, f"{field}__date__lte": end}


def invoice_register(facility, start, end):
    """Every invoice issued between two dates, in number order: the sales book."""
    return with_balances(issued(facility).filter(**_between("finalised_at", start, end))).select_related("payer").order_by("fiscal_year", "number")


def credit_note_register(facility, start, end):
    return CreditNote.objects.filter(facility=facility, **_between("created_at", start, end)).select_related("invoice").order_by(
        "fiscal_year", "number")


def tax_summary(facility, start, end) -> list[dict]:
    """Taxable amount and tax per tax and rate, credit notes already taken off."""
    totals = defaultdict(lambda: [money.ZERO, money.ZERO])
    lines = InvoiceLine.objects.filter(invoice__in=issued(facility).filter(**_between("finalised_at", start, end)))
    for name, rate, net, tax in lines.order_by().values_list("tax_name", "tax_rate").annotate(Sum("net"), Sum("tax")):
        totals[name, rate][0] += net
        totals[name, rate][1] += tax
    notes = CreditNote.objects.filter(facility=facility, **_between("created_at", start, end))
    for name, rate, net, tax in notes.order_by().values_list("lines__invoice_line__tax_name", "lines__invoice_line__tax_rate").annotate(
            Sum("lines__net"), Sum("lines__tax")):
        totals[name, rate][0] -= net
        totals[name, rate][1] -= tax
    return [{"tax_name": name, "tax_rate": rate, "net": net, "tax": tax} for (name, rate), (net, tax) in sorted(totals.items())]


def revenue_by_head(facility, start, end) -> dict:
    """Revenue head -> amount without tax, credit notes already taken off."""
    totals = defaultdict(lambda: money.ZERO)
    for head, net in InvoiceLine.objects.filter(
            invoice__in=issued(facility).filter(**_between("finalised_at", start, end))).order_by().values_list("head").annotate(Sum("net")):
        totals[head] += net
    for head, net in CreditNote.objects.filter(facility=facility, **_between("created_at", start, end)).order_by().values_list(
            "lines__invoice_line__head").annotate(Sum("lines__net")):
        totals[head] -= net
    return dict(totals)


def collections(facility, start, end) -> list[dict]:
    """Money received and returned per method."""
    return _by_method(Receipt.objects.filter(facility=facility, **_between("created_at", start, end)))


def open_shifts(facility):
    return CashierShift.objects.filter(facility=facility, status=CashierShift.Status.OPEN)


# ---------------------------------------------------------------- questions from other modules

def _unsettled(invoices):
    return with_balances(invoices.filter(status=Invoice.Status.FINALISED)).exclude(balance=0)


def _held_deposits(**filters):
    return DepositEntry.objects.filter(**filters).order_by().values("facility_id", "patient_id").annotate(x=Sum("amount")).exclude(x=0)


def module_blocker(facility, module) -> str:
    """Why the module cannot be switched off now, or an empty string."""
    refunds = Refund.objects.filter(facility=facility, status__in=Refund.OPEN)
    if module == "billing":
        drafts = Invoice.objects.filter(facility=facility, status=Invoice.Status.DRAFT).count()
        unsettled = _unsettled(Invoice.objects.filter(facility=facility)).count()
        if drafts or unsettled or refunds.filter(invoice__isnull=False).exists():
            return f"Billing cannot be disabled while {drafts} drafts and {unsettled} unsettled invoices exist."
    elif module == "cashier":
        shifts = open_shifts(facility).count()
        if shifts or refunds.exists():
            return f"Cashier cannot be disabled while {shifts} shifts are open or refunds are waiting."
    elif module == "deposits" and _held_deposits(facility=facility).exists():
        return "Deposits cannot be disabled while the hospital holds patients' deposits."
    return ""


def merge_rows(patient_ids) -> dict:
    """The money records a patient merge must hold still. The caller has the patients locked,
    and every service here locks the patient first."""
    invoices = Invoice.objects.filter(patient_id__in=patient_ids)
    waiting = PendingCharge.objects.filter(patient_id__in=patient_ids, status=PendingCharge.Status.PENDING).select_related("facility")
    billed_here = {row.facility for row in waiting}
    billed_here = [facility for facility in billed_here if is_module_enabled(facility, "billing")]  # elsewhere nobody can bill or cancel them
    return {
        "waiting_charges": list(waiting.filter(facility__in=billed_here).order_by("pk").values("id", "updated_at")),
        "draft_invoices": list(invoices.filter(status=Invoice.Status.DRAFT).order_by("pk").values("id", "version")),
        "unsettled_invoices": list(_unsettled(invoices).order_by("pk").values("id", "balance")),
        "deposits_held": [{"patient_id": row["patient_id"], "amount": row["x"]} for row in _held_deposits(patient_id__in=patient_ids)],
        "open_refunds": list(Refund.objects.filter(patient_id__in=patient_ids, status__in=Refund.OPEN).order_by("pk").values("id", "status")),
    }


def merge_blockers(rows) -> list[str]:
    messages = {
        "waiting_charges": "Charges are waiting to be billed. Bill or cancel them first.",
        "draft_invoices": "A draft invoice exists. Finalise or discard it first.",
        "unsettled_invoices": "An invoice is not settled.", "deposits_held": "The hospital holds a deposit for the patient.",
        "open_refunds": "A refund is waiting to be paid."}
    return [message for name, message in messages.items() if rows[name]]
