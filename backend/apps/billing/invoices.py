"""From waiting charges to a finalised invoice, and its corrections."""
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from apps.charges import services as charges
from apps.platform_ops.outbox import emit_event
from apps.charges.models import PendingCharge
from apps.core.services import next_number
from apps.ipd.models import Admission
from apps.stores.services import current_bs_fiscal_year

from . import money, selectors
from .base import BillingConflict, BillingError, audit, hold_modules, lock_patient, required
from .models import CreditApproval, CreditNote, CreditNoteLine, Invoice, InvoiceLine, Payer, ServiceItem
from .pricing import PriceBook, current_settings

LINE_FIELDS = ("code", "description", "head", "quantity", "covered", "unit_price", "problem", "gross", "discount", "tax_name",
               "tax_rate", "tax_inclusive", "net", "tax", "total")


def number_for(facility, prefix) -> tuple[str, str]:
    """(number, fiscal year). Gap-free: the number is taken in the transaction that saves the document."""
    year = current_bs_fiscal_year()
    return f"{prefix}/{year}/{next_number(facility.code, prefix, year):05d}", year


# ---------------------------------------------------------------- charges

@transaction.atomic
def add_charge(*, facility, patient_id, service_id, quantity, key, user, request=None) -> PendingCharge:
    """Something done that no module recorded, entered at the billing desk. It waits like any other."""
    hold_modules(facility, "billing")
    patient = lock_patient(patient_id)
    service = ServiceItem.objects.filter(pk=service_id, facility=facility, is_active=True).first()
    if service is None:
        raise BillingError("Choose a service that is in use at this facility.")
    row = charges.capture_charge(
        facility=facility, patient=patient, source_module="billing", source_type="desk", source_id=key, service_code=service.code,
        description=service.name, quantity=quantity)
    audit(request, user, facility, "billing.charge.added", "pending_charge", row.pk, code=service.code)
    return row


@transaction.atomic
def waive_charge(*, facility, charge_id, reason, user, request=None) -> PendingCharge:
    """Decide not to bill a waiting charge. Needs the approve permission, checked by the view."""
    reason = required(reason, "Give a reason for not billing this.")
    charge = PendingCharge.objects.get(pk=charge_id, facility=facility)
    lock_patient(charge.patient_id, new_work=False)
    if InvoiceLine.objects.filter(charge=charge).exists() and charge.status == PendingCharge.Status.PENDING:
        raise BillingConflict("This charge is on a draft invoice. Take it off the draft first.")
    return charges.cancel_charge(facility=facility, charge_id=charge.pk, reason=reason, actor=user, request=request)


# ---------------------------------------------------------------- drafts

def _lock_invoice(facility, invoice_id, *, new_work=True) -> Invoice:
    patient_id = Invoice.objects.filter(pk=invoice_id, facility=facility).values_list("patient_id", flat=True).first()
    if patient_id is None:
        raise BillingError("Invoice not found.")
    patient = lock_patient(patient_id, new_work=new_work)
    invoice = Invoice.objects.select_for_update().filter(pk=invoice_id).first()
    if invoice is None:
        raise BillingConflict("This draft was discarded.")
    invoice.patient = patient
    return invoice


def _lock_draft(facility, invoice_id, version=None) -> Invoice:
    invoice = _lock_invoice(facility, invoice_id)
    if invoice.status != Invoice.Status.DRAFT:
        raise BillingConflict(f"Invoice {invoice.number} is finalised and cannot be changed. Use a credit note.")
    if version is not None and version != invoice.version:
        raise BillingConflict("Someone else changed this draft. Reload it first.")
    return invoice


def _payer(facility, payer_id):
    if payer_id is None:
        return None
    payer = Payer.objects.filter(pk=payer_id, facility=facility, is_active=True).first()
    if payer is None:
        raise BillingError("Choose a payer that is in use at this facility.")
    return payer


def _priced(invoice, rows, book=None):
    book = book or PriceBook(invoice.facility)
    return book.lines(rows, payer_id=invoice.payer_id, discount_kind=invoice.discount_kind, discount_value=invoice.discount_value)


def _write(invoice, rows, *, created_by):
    """Price the charges again and replace the draft's lines. An approval covers one exact
    discount on one exact amount, so any change of either withdraws it."""
    lines, totals = _priced(invoice, rows)
    if (invoice.gross, invoice.discount) != (totals["gross"], totals["discount"]):
        invoice.discount_approved_by = invoice.discount_approved_at = None
    for name, value in totals.items():
        setattr(invoice, name, value)
    invoice.version += 1
    invoice.save()
    invoice.lines.all().delete()
    InvoiceLine.objects.bulk_create([
        InvoiceLine(tenant_id=invoice.tenant_id, facility_id=invoice.facility_id, invoice=invoice, created_by=created_by, **line)
        for line in lines])
    return invoice


def _choose(facility, patient_id, charge_ids, invoice=None) -> list[PendingCharge]:
    rows = list(PendingCharge.objects.filter(
        pk__in=charge_ids, facility=facility, patient_id=patient_id, status=PendingCharge.Status.PENDING,
    ).order_by("occurred_at", "created_at", "pk"))
    if len(rows) != len(set(charge_ids)):
        raise BillingConflict("Some charges are no longer waiting. Reload and choose again.")
    if InvoiceLine.objects.filter(charge__in=rows).exclude(invoice=invoice).exists():
        raise BillingConflict("Some charges are already on another draft.")
    return rows


@transaction.atomic
def create_draft(*, facility, patient_id, user, admission_id=None, charge_ids=None, payer_id=None, request=None) -> Invoice:
    """Collect the waiting charges of an outpatient, or of one admission. For a patient still in
    a bed the completed bed days are charged first, so an interim bill includes them."""
    hold_modules(facility, "billing")
    lock_patient(patient_id)
    admission = None
    if admission_id is not None:
        admission = Admission.objects.select_for_update(of=("self",)).filter(
            pk=admission_id, facility=facility, patient_id=patient_id).exclude(status=Admission.Status.CANCELLED).first()
        if admission is None:
            raise BillingError("Choose an admission of this patient.")
        if admission.status == Admission.Status.ADMITTED:
            from apps.ipd.discharge import capture_bed_time
            capture_bed_time(admission, timezone.now(), completed_only=True)
    if Invoice.objects.filter(facility=facility, patient_id=patient_id, admission=admission, status=Invoice.Status.DRAFT).exists():
        raise BillingConflict("There is already a draft for this. Open it, or discard it first.")
    if charge_ids is None:
        charge_ids = [row.pk for row in selectors.waiting_charges(facility, patient_id, admission) if not hasattr(row, "invoice_line")]
    if not charge_ids:
        raise BillingError("Nothing is waiting to be billed.")
    rows = _choose(facility, patient_id, charge_ids)
    invoice = Invoice.objects.create(
        facility=facility, patient_id=patient_id, admission=admission, payer=_payer(facility, payer_id), kind=_kind(admission),
        version=0, created_by=user)
    _write(invoice, rows, created_by=user)
    audit(request, user, facility, "billing.draft.created", "invoice", invoice.pk, lines=len(rows))
    return invoice


def _kind(admission):
    if admission is None:
        return Invoice.Kind.OP
    return Invoice.Kind.IP_INTERIM if admission.status == Admission.Status.ADMITTED else Invoice.Kind.IP_FINAL


@transaction.atomic
def update_draft(*, facility, invoice_id, version, user, request=None, charge_ids=None, **fields) -> Invoice:
    """Change what is on the draft or who it is for, and price it again. Without `charge_ids`
    the same charges stay, except any that were cancelled meanwhile."""
    invoice = _lock_draft(facility, invoice_id, version)
    if "payer_id" in fields:
        invoice.payer = _payer(facility, fields.pop("payer_id"))
    for name in ("buyer_name", "buyer_tax_number"):
        if name in fields:
            setattr(invoice, name, fields[name].strip())
    if charge_ids is None:
        charge_ids = list(PendingCharge.objects.filter(
            invoice_line__invoice=invoice, status=PendingCharge.Status.PENDING).values_list("pk", flat=True))
    if not charge_ids:
        raise BillingError("A bill needs at least one charge. Discard the draft instead.")
    return _write(invoice, _choose(facility, invoice.patient_id, charge_ids, invoice), created_by=user)


@transaction.atomic
def discard_draft(*, facility, invoice_id, user, request=None) -> None:
    """The charges wait again. Nothing was issued, so no number is lost."""
    invoice = _lock_draft(facility, invoice_id)
    audit(request, user, facility, "billing.draft.discarded", "invoice", invoice.pk)
    invoice.lines.all().delete()
    invoice.delete()


# ---------------------------------------------------------------- discount

def discount_needs_approval(invoice, settings) -> bool:
    return bool(settings) and invoice.discount * 100 > settings.discount_limit_percent * invoice.gross


@transaction.atomic
def set_discount(*, facility, invoice_id, version, kind, value, reason, user, request=None) -> Invoice:
    """`kind` percent or amount; empty removes the discount."""
    invoice = _lock_draft(facility, invoice_id, version)
    if kind:
        if value <= 0 or value > (100 if kind == Invoice.DiscountKind.PERCENT else invoice.gross):
            raise BillingError("The discount must be more than zero and not more than the bill.")
        invoice.discount_kind, invoice.discount_value = kind, value
        invoice.discount_reason, invoice.discount_by = required(reason, "Give a reason for the discount."), user
    else:
        invoice.discount_kind, invoice.discount_value, invoice.discount_reason, invoice.discount_by = "", money.ZERO, "", None
    invoice.discount_approved_by = invoice.discount_approved_at = None
    _write(invoice, [line.charge for line in invoice.lines.select_related("charge")], created_by=user)
    audit(request, user, facility, "billing.discount.set", "invoice", invoice.pk, kind=kind, value=str(value), amount=str(invoice.discount))
    return invoice


@transaction.atomic
def decide_discount(*, facility, invoice_id, version, approve, user, request=None) -> Invoice:
    """A second person agrees, or removes the discount. Needs the approve permission."""
    invoice = _lock_draft(facility, invoice_id, version)
    if not invoice.discount_kind:
        raise BillingConflict("There is no discount on this draft.")
    if invoice.discount_by_id == user.pk:
        raise BillingError("Another person must approve a discount you gave.")
    amount = invoice.discount
    if approve:
        invoice.discount_approved_by, invoice.discount_approved_at = user, timezone.now()
        invoice.version += 1
        invoice.save()
    else:
        invoice = set_discount(facility=facility, invoice_id=invoice.pk, version=version, kind="", value=money.ZERO, reason="",
                               user=user, request=request)
    audit(request, user, facility, "billing.discount.approved" if approve else "billing.discount.rejected", "invoice", invoice.pk,
          amount=str(amount))
    return invoice


# ---------------------------------------------------------------- finalise

def _same(stored, fresh) -> bool:
    return len(stored) == len(fresh) and all(
        line.charge_id == row["charge"].pk and all(getattr(line, name) == row[name] for name in LINE_FIELDS)
        for line, row in zip(stored, fresh))


@transaction.atomic
def finalise(*, facility, invoice_id, version, user, request=None, now=None) -> Invoice:
    """Issue the invoice: numbered, its charges billed, and never changed again."""
    hold_modules(facility, "billing")
    invoice = _lock_draft(facility, invoice_id, version)
    settings = current_settings(facility)
    if settings is None:
        raise BillingError("Save the billing rules in Billing setup before finalising invoices.")
    stored = list(invoice.lines.all())
    rows = {row.pk: row for row in PendingCharge.objects.select_for_update().filter(
        pk__in=[line.charge_id for line in stored]).order_by("pk")}
    if any(row.status != PendingCharge.Status.PENDING for row in rows.values()):
        raise BillingConflict("A charge on this draft was cancelled. Refresh the draft and check it again.")
    fresh, _ = _priced(invoice, [rows[line.charge_id] for line in stored])
    if not _same(stored, fresh):
        raise BillingConflict("Prices changed since this draft was made. Refresh the draft and check it again.")
    problems = [line.problem for line in stored if line.problem]
    if problems:
        raise BillingError(" ".join(dict.fromkeys(problems)))
    if discount_needs_approval(invoice, settings) and invoice.discount_approved_by_id is None:
        raise BillingError("This discount is above the limit. Another authorised person must approve it first.")
    invoice.number, invoice.fiscal_year = number_for(facility, "INV")
    for line in stored:
        charges.mark_billed(facility=facility, charge_id=line.charge_id, reference=invoice.number)
    invoice.kind = _kind(invoice.admission)
    invoice.status, invoice.settings, invoice.version = Invoice.Status.FINALISED, settings, invoice.version + 1
    invoice.finalised_at, invoice.finalised_by = now or timezone.now(), user
    invoice.patient_name, invoice.patient_uhid = invoice.patient.name, invoice.patient.uhid
    invoice.save()
    audit(request, user, facility, "billing.invoice.finalised", "invoice", invoice.pk, number=invoice.number, total=str(invoice.total),
          discount=str(invoice.discount))
    emit_event(facility=facility, event_type="invoice.finalised", aggregate_type="invoice", aggregate_id=invoice.pk, payload={"number": invoice.number, "kind": invoice.kind, "total": str(invoice.total)})
    return invoice


# ---------------------------------------------------------------- corrections

def _lock_issued(facility, invoice_id) -> Invoice:
    invoice = _lock_invoice(facility, invoice_id, new_work=False)
    if invoice.status != Invoice.Status.FINALISED:
        raise BillingConflict("This invoice is still a draft. Change it directly.")
    return invoice


def _credited(line) -> dict:
    rows = list(line.credits.all())
    return {name: sum((getattr(row, name) for row in rows), Decimal("0")) for name in ("quantity", "net", "tax")}


def creditable(line) -> Decimal:
    """How much of a line can still be credited. What a package covered was never charged."""
    return line.quantity - line.covered - _credited(line)["quantity"]


@transaction.atomic
def issue_credit_note(*, facility, invoice_id, reason, user, quantities=None, bill_again=False, credited=None, request=None) -> CreditNote:
    """Take back part of a finalised invoice: {line id: quantity}, or everything left when None.
    `credited` is what the user saw as already credited, so a repeated click is refused."""
    invoice = _lock_issued(facility, invoice_id)
    reason = required(reason, "Give a reason for the credit note.")
    if credited is not None and credited != selectors.balances(invoice)["credited"]:
        raise BillingConflict("Another credit note was issued meanwhile. Reload the invoice first.")
    if bill_again and quantities is not None:
        raise BillingError("Only a whole invoice can be cancelled and billed again.")
    lines = {line.pk: line for line in invoice.lines.select_related("charge").prefetch_related("credits")}
    if quantities is None:
        quantities = {pk: creditable(line) for pk, line in lines.items() if creditable(line) > 0}
    if not quantities:
        raise BillingConflict("Everything on this invoice is already credited.")
    rows = []
    for pk, quantity in quantities.items():
        line = lines.get(pk)
        if line is None:
            raise BillingError("Choose lines of this invoice.")
        if quantity <= 0 or quantity > creditable(line):
            raise BillingError(f"{line.description}: at most {creditable(line).normalize():f} can be credited.")
        before, billed = _credited(line), line.quantity - line.covered
        parts = {name: money.portion(getattr(line, name), before["quantity"] + quantity, billed) - before[name] for name in ("net", "tax")}
        rows.append(CreditNoteLine(facility=facility, invoice_line=line, quantity=quantity, created_by=user,
                                   total=parts["net"] + parts["tax"], **parts))
    number, year = number_for(facility, "CN")
    note = CreditNote.objects.create(
        facility=facility, invoice=invoice, number=number, fiscal_year=year, reason=reason, bill_again=bill_again, created_by=user,
        **{name: sum((getattr(row, name) for row in rows), money.ZERO) for name in ("net", "tax", "total")})
    left = {pk: line.quantity - _credited(line)["quantity"] for pk, line in lines.items()}
    for row in rows:
        row.credit_note = note
        row.save()
    if bill_again:
        for pk, line in lines.items():
            if left[pk] > 0 and line.charge.source_cancelled_at is None:
                charges.bill_again(charge=line.charge, quantity=left[pk])
    audit(request, user, facility, "billing.credit_note.issued", "invoice", invoice.pk, number=note.number, total=str(note.total),
          bill_again=bill_again)
    return note


@transaction.atomic
def credit_returned_charge(*, facility, charge, quantity, reason, user, request=None) -> CreditNote | None:
    """For pharmacy: a billed medicine came back. Credits it on its invoice; giving the money
    back is the cashier's step. None when a package covered it and nothing was charged."""
    line = InvoiceLine.objects.filter(charge=charge, facility=facility, invoice__status=Invoice.Status.FINALISED).first()
    if line is None:
        raise BillingError(f"This medicine is already billed ({charge.billed_reference}). Billing must refund it.")
    quantity = min(quantity, creditable(line))
    if quantity <= 0:
        return None
    return issue_credit_note(facility=facility, invoice_id=line.invoice_id, reason=reason, user=user, quantities={line.pk: quantity},
                             request=request)


@transaction.atomic
def settle_returned_charge(*, facility, charge, quantity, reason, user, request=None) -> tuple[CreditNote | None, object | None]:
    """Credit a returned billed medicine on its finalised invoice and queue a cashier refund if overpaid."""
    note = credit_returned_charge(facility=facility, charge=charge, quantity=quantity, reason=reason, user=user, request=request)
    refund = None
    if note is not None and current_settings(facility) is not None:
        amount = selectors.refundable(note.invoice)
        if amount > money.ZERO:
            from . import cashdesk
            refund = cashdesk.request_refund(
                facility=facility, invoice_id=note.invoice_id, amount=amount, reason=reason, user=user, request=request
            )
    return note, refund


@transaction.atomic
def sync_draft_after_return(*, facility, charge, replacement=None, user, request=None) -> None:
    """If a returned pending charge sat on a draft invoice, reprice the draft or discard it if empty."""
    draft_line = InvoiceLine.objects.select_related("invoice").filter(
        charge=charge, facility=facility, invoice__status=Invoice.Status.DRAFT
    ).first()
    if draft_line is None:
        return
    invoice = _lock_draft(facility, draft_line.invoice_id)
    keep_ids = list(
        PendingCharge.objects.filter(invoice_line__invoice=invoice, status=PendingCharge.Status.PENDING)
        .exclude(pk=charge.pk)
        .values_list("pk", flat=True)
    )
    if replacement is not None:
        keep_ids.append(replacement.pk)
    if keep_ids:
        update_draft(facility=facility, invoice_id=invoice.pk, version=invoice.version, user=user,
                     charge_ids=keep_ids, request=request)
    else:
        discard_draft(facility=facility, invoice_id=invoice.pk, user=user, request=request)


@transaction.atomic
def approve_credit(*, facility, invoice_id, amount, reason, user, payer_id=None, due_date=None, request=None) -> CreditApproval:
    """Accept that `amount` of this bill is paid later. The newest approval counts; zero withdraws
    it. Needs the approve permission, and not from the person who issued the bill."""
    hold_modules(facility, "billing")
    invoice = _lock_issued(facility, invoice_id)
    if invoice.finalised_by_id == user.pk:
        raise BillingError("Another person must approve credit on a bill you issued.")
    if amount < 0 or amount > max(selectors.balances(invoice)["balance"], money.ZERO):
        raise BillingError("The credit cannot be more than what is still due.")
    row = CreditApproval.objects.create(
        facility=facility, invoice=invoice, payer=_payer(facility, payer_id), amount=amount, due_date=due_date,
        reason=required(reason, "Give a reason for the credit."), created_by=user)
    audit(request, user, facility, "billing.credit.approved", "invoice", invoice.pk, amount=str(amount), payer=str(payer_id or ""))
    return row
