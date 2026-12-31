"""Shifts, payments, refunds and deposits. Every ledger here only grows."""
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import money, selectors
from .base import BillingConflict, BillingError, audit, fingerprint, hold_modules, lock_patient, replay, required
from .invoices import _lock_issued, _payer, number_for
from .models import CashierShift, DepositEntry, Invoice, Receipt, ReceiptTender, Refund, ShiftAcceptance
from .pricing import current_settings

CASH = ReceiptTender.Method.CASH


# ---------------------------------------------------------------- shifts

@transaction.atomic
def open_shift(*, facility, counter, opening_cash, user, request=None) -> CashierShift:
    hold_modules(facility, "cashier")
    if opening_cash < 0:
        raise BillingError("Opening cash cannot be negative.")
    number, _ = number_for(facility, "SHF")
    try:
        with transaction.atomic():
            shift = CashierShift.objects.create(
                facility=facility, number=number, cashier=user, counter=required(counter, "Name the counter."),
                opening_cash=opening_cash, opened_at=timezone.now(), created_by=user)
    except IntegrityError as problem:
        raise BillingConflict("You already have an open shift, or this counter has one.") from problem
    audit(request, user, facility, "cashier.shift.opened", "cashier_shift", shift.pk, number=number, opening_cash=str(opening_cash))
    return shift


def _own_open_shift(facility, user) -> CashierShift:
    shift = CashierShift.objects.select_for_update().filter(
        facility=facility, cashier=user, status=CashierShift.Status.OPEN).first()
    if shift is None:
        raise BillingError("Open your cashier shift first.")
    return shift


@transaction.atomic
def close_shift(*, facility, shift_id, counted_cash, user, variance_reason="", handed_to_id=None, can_oversee=False,
                request=None) -> CashierShift:
    """Count the drawer. Any difference from the expected cash needs a reason; the cash may be
    handed to a named person, who confirms it with accept_handover."""
    shift = CashierShift.objects.select_for_update().filter(pk=shift_id, facility=facility).first()
    if shift is None or (shift.cashier_id != user.pk and not can_oversee):
        raise BillingError("Only the cashier or a supervisor can close this shift.")
    if shift.status != CashierShift.Status.OPEN:
        raise BillingConflict("This shift is already closed.")
    if counted_cash < 0:
        raise BillingError("Counted cash cannot be negative.")
    if handed_to_id is not None and not selectors.handover_people(facility).filter(pk=handed_to_id).exclude(pk=shift.cashier_id).exists():
        raise BillingError("Hand the cash to another cashier or a supervisor of this facility.")
    expected = selectors.shift_totals(shift)["expected_cash"]
    variance = counted_cash - expected
    if variance and not variance_reason.strip():
        raise BillingError(f"The count is {abs(variance)} {'over' if variance > 0 else 'short'} of the expected {expected}. "
                           "Count again, or give a reason for the difference.")
    shift.status, shift.closed_at, shift.closed_by = CashierShift.Status.CLOSED, timezone.now(), user
    shift.expected_cash, shift.counted_cash, shift.variance = expected, counted_cash, variance
    shift.variance_reason, shift.handed_to_id = variance_reason.strip() if variance else "", handed_to_id
    shift.save()
    audit(request, user, facility, "cashier.shift.closed", "cashier_shift", shift.pk, number=shift.number, expected=str(expected),
          counted=str(counted_cash), variance=str(variance), handed_to=str(handed_to_id or ""))
    return shift


@transaction.atomic
def accept_handover(*, facility, shift_id, counted_cash, user, note="", request=None) -> ShiftAcceptance:
    shift = CashierShift.objects.select_for_update().filter(pk=shift_id, facility=facility, handed_to=user).first()
    if shift is None:
        raise BillingError("This cash was not handed to you.")
    if hasattr(shift, "acceptance"):
        raise BillingConflict("This handover is already accepted.")
    if counted_cash != shift.counted_cash and not note.strip():
        raise BillingError(f"The cashier counted {shift.counted_cash}. Count again, or write a note about the difference.")
    row = ShiftAcceptance.objects.create(facility=facility, shift=shift, counted_cash=counted_cash, note=note.strip(), created_by=user)
    audit(request, user, facility, "cashier.handover.accepted", "cashier_shift", shift.pk, counted=str(counted_cash))
    return row


# ---------------------------------------------------------------- receipts

def _checked_tenders(tenders) -> tuple[Decimal, Decimal]:
    """(total, cash) of [{method, amount, reference}]."""
    if not tenders or any(row["amount"] <= 0 for row in tenders):
        raise BillingError("Enter how much is paid and how.")
    for row in tenders:
        if row["method"] != CASH and not (row.get("reference") or "").strip():
            raise BillingError("Enter the reference number of every payment that is not cash.")
    return (sum((row["amount"] for row in tenders), money.ZERO),
            sum((row["amount"] for row in tenders if row["method"] == CASH), money.ZERO))


def _print(*parts, tenders):
    return fingerprint(*parts, [[row["method"], str(row["amount"]), row.get("reference") or ""] for row in tenders])


def _receipt(*, facility, kind, patient, tenders, user, key, print_, shift, amount, cash, request, **fields) -> Receipt:
    number, _ = number_for(facility, Receipt.PREFIX[kind])
    row = Receipt.objects.create(
        facility=facility, number=number, kind=kind, patient=patient, shift=shift, amount=amount, cash=cash, request_key=key,
        fingerprint=print_, created_by=user, **fields)
    for tender in tenders:
        ReceiptTender.objects.create(
            facility=facility, receipt=row, method=tender["method"], amount=tender["amount"],
            reference=(tender.get("reference") or "").strip(), created_by=user)
    audit(request, user, facility, f"cashier.{kind}.recorded", "receipt", row.pk, number=number, amount=str(amount), cash=str(cash),
          shift=shift.number if shift else "")
    return row


@transaction.atomic
def take_payment(*, facility, invoice_id, tenders, key, user, payer_id=None, keep_excess=False, note="", at_counter=True,
                 request=None) -> tuple[Receipt, bool]:
    """Receive money for a finalised invoice, in full or in part. (receipt, False) when the same
    key was already used. More than the balance is refused unless `keep_excess` records the
    rest as the patient's deposit.

    `at_counter=False` is for claims and gateways: no shift, and therefore no cash."""
    hold_modules(facility, "billing", *(["cashier"] if at_counter else []), *(["deposits"] if keep_excess else []))
    invoice = _lock_issued(facility, invoice_id)
    print_ = _print("payment", str(invoice.pk), str(payer_id or ""), keep_excess, tenders=tenders)
    if done := replay(Receipt, facility, key, print_):
        return done, False
    amount, cash = _checked_tenders(tenders)
    due = selectors.balances(invoice)["balance"]
    if due <= 0:
        raise BillingConflict("Nothing is due on this invoice.")
    excess = max(amount - due, money.ZERO)
    if excess and not keep_excess:
        raise BillingError(f"Only {due} is due. Take that amount, or keep the extra {excess} as the patient's deposit.")
    if excess and invoice.patient.status == "merged":
        raise BillingError("This record was merged into another patient, so it cannot hold a deposit.")
    if cash and not at_counter:
        raise BillingError("Cash is received at a cashier counter.")
    shift = _own_open_shift(facility, user) if at_counter else None
    receipt = _receipt(
        facility=facility, kind=Receipt.Kind.PAYMENT, patient=invoice.patient, invoice=invoice, payer=_payer(facility, payer_id),
        tenders=tenders, user=user, key=key, print_=print_, shift=shift, amount=amount, cash=cash, to_invoice=amount - excess,
        to_deposit=excess, note=note.strip(), request=request)
    if excess:
        DepositEntry.objects.create(facility=facility, patient=invoice.patient, kind=DepositEntry.Kind.ADVANCE, amount=excess,
                                    receipt=receipt, created_by=user)
    return receipt, True


# ---------------------------------------------------------------- deposits

@transaction.atomic
def receive_deposit(*, facility, patient_id, tenders, key, user, note="", request=None) -> tuple[Receipt, bool]:
    hold_modules(facility, "deposits", "cashier")
    patient = lock_patient(patient_id)
    print_ = _print("deposit", str(patient.pk), tenders=tenders)
    if done := replay(Receipt, facility, key, print_):
        return done, False
    amount, cash = _checked_tenders(tenders)
    receipt = _receipt(
        facility=facility, kind=Receipt.Kind.DEPOSIT, patient=patient, tenders=tenders, user=user, key=key, print_=print_,
        shift=_own_open_shift(facility, user), amount=amount, cash=cash, to_deposit=amount, note=note.strip(), request=request)
    DepositEntry.objects.create(facility=facility, patient=patient, kind=DepositEntry.Kind.RECEIVED, amount=amount, receipt=receipt,
                                created_by=user)
    return receipt, True


def _move(facility, invoice_id, amount, key, user, request, *, kind, check) -> tuple[DepositEntry, bool]:
    """Between the deposit and a bill. No money crosses the counter, so there is no receipt."""
    hold_modules(facility, "billing", "deposits")
    invoice = _lock_issued(facility, invoice_id)
    print_ = fingerprint(kind, str(invoice.pk), str(amount))
    if done := replay(DepositEntry, facility, key, print_):
        return done, False
    if amount <= 0:
        raise BillingError("Enter an amount above zero.")
    check(invoice)
    entry = DepositEntry.objects.create(
        facility=facility, patient=invoice.patient, invoice=invoice, kind=kind, created_by=user, request_key=key, fingerprint=print_,
        amount=-amount if kind == DepositEntry.Kind.APPLIED else amount)
    audit(request, user, facility, f"deposits.{kind}", "invoice", invoice.pk, amount=str(amount))
    return entry, True


@transaction.atomic
def apply_deposit(*, facility, invoice_id, amount, key, user, request=None) -> tuple[DepositEntry, bool]:
    def check(invoice):
        available, due = selectors.deposit_available(facility, invoice.patient_id), selectors.balances(invoice)["balance"]
        if amount > available:
            raise BillingError(f"Only {available} of the deposit can be used.")
        if amount > due:
            raise BillingError(f"Only {max(due, money.ZERO)} is due on this invoice.")

    return _move(facility, invoice_id, amount, key, user, request, kind=DepositEntry.Kind.APPLIED, check=check)


@transaction.atomic
def keep_as_deposit(*, facility, invoice_id, amount, key, user, request=None) -> tuple[DepositEntry, bool]:
    """An overpaid bill (after a credit note) becomes deposit instead of being paid out."""
    def check(invoice):
        lock_patient(invoice.patient_id)
        available = selectors.refundable(invoice)
        if amount > available:
            raise BillingError(f"Only {available} was overpaid on this invoice.")

    return _move(facility, invoice_id, amount, key, user, request, kind=DepositEntry.Kind.FROM_BILL, check=check)


# ---------------------------------------------------------------- refunds

@transaction.atomic
def request_refund(*, facility, amount, reason, user, invoice_id=None, patient_id=None, request=None) -> Refund:
    """Ask to give back an overpaid bill, or unused deposit. The amount is set aside at once.
    Refunds up to the limit are ready to pay; what one patient gets back in a day is added up,
    so a large refund cannot be split to avoid the second person."""
    hold_modules(facility, "billing" if invoice_id else "deposits", "cashier")
    settings = current_settings(facility)
    if settings is None:
        raise BillingError("Save the billing rules in Billing setup first: they set the refund limit.")
    invoice = _lock_issued(facility, invoice_id) if invoice_id else None
    patient = invoice.patient if invoice else lock_patient(patient_id, new_work=False)
    available = selectors.refundable(invoice) if invoice else selectors.deposit_available(facility, patient.pk)
    if amount <= 0 or amount > available:
        raise BillingError(f"At most {available} can be refunded.")
    earlier = sum(Refund.objects.filter(
        facility=facility, patient=patient, needs_approval=False, status__in=[Refund.Status.APPROVED, Refund.Status.PAID],
        created_at__date=timezone.localdate()).values_list("amount", flat=True), money.ZERO)
    needs_approval = earlier + amount > settings.refund_limit
    row = Refund.objects.create(
        facility=facility, patient=patient, invoice=invoice, amount=amount, needs_approval=needs_approval, created_by=user,
        reason=required(reason, "Give a reason for the refund."),
        status=Refund.Status.REQUESTED if needs_approval else Refund.Status.APPROVED)
    audit(request, user, facility, "cashier.refund.requested", "refund", row.pk, amount=str(amount), needs_approval=needs_approval)
    return row


def _lock_refund(facility, refund_id, *statuses) -> Refund:
    patient_id = Refund.objects.filter(pk=refund_id, facility=facility).values_list("patient_id", flat=True).first()
    if patient_id is None:
        raise BillingError("Refund not found.")
    lock_patient(patient_id, new_work=False)
    refund = Refund.objects.select_for_update(of=("self",)).select_related("invoice", "patient").get(pk=refund_id)
    if refund.status not in statuses:
        raise BillingConflict(f"This refund is already {refund.get_status_display().lower()}.")
    return refund


@transaction.atomic
def decide_refund(*, facility, refund_id, approve, user, note="", request=None) -> Refund:
    refund = _lock_refund(facility, refund_id, Refund.Status.REQUESTED)
    if refund.created_by_id == user.pk:
        raise BillingError("Another person must approve a refund you asked for.")
    if not approve:
        note = required(note, "Give a reason for rejecting the refund.")
    refund.status = Refund.Status.APPROVED if approve else Refund.Status.REJECTED
    refund.decided_by, refund.decided_at, refund.decision_note = user, timezone.now(), note.strip()
    refund.save()
    audit(request, user, facility, f"cashier.refund.{refund.status}", "refund", refund.pk, amount=str(refund.amount))
    return refund


@transaction.atomic
def withdraw_refund(*, facility, refund_id, user, request=None) -> Refund:
    """The refund will not be paid after all: the money set aside is free again."""
    refund = _lock_refund(facility, refund_id, *Refund.OPEN)
    refund.status = Refund.Status.WITHDRAWN
    refund.save(update_fields=["status"])
    audit(request, user, facility, "cashier.refund.withdrawn", "refund", refund.pk, amount=str(refund.amount))
    return refund


@transaction.atomic
def pay_refund(*, facility, refund_id, tenders, key, user, request=None) -> tuple[Receipt, bool]:
    """Hand the money back from the cashier's own open shift."""
    hold_modules(facility, "cashier")
    refund = _lock_refund(facility, refund_id, Refund.Status.APPROVED, Refund.Status.PAID)
    print_ = _print("refund", str(refund.pk), tenders=tenders)
    if done := replay(Receipt, facility, key, print_):
        return done, False
    if refund.status == Refund.Status.PAID:
        raise BillingConflict("This refund is already paid.")
    if refund.decided_by_id == user.pk:
        raise BillingError("The person who approved a refund cannot also pay it out.")
    amount, cash = _checked_tenders(tenders)
    if amount != refund.amount:
        raise BillingError(f"Pay exactly {refund.amount}.")
    shift = _own_open_shift(facility, user)
    if cash > selectors.shift_totals(shift)["expected_cash"]:
        raise BillingError("There is not enough cash in your drawer for this refund.")
    of_bill = refund.invoice_id is not None
    if of_bill:
        Invoice.objects.select_for_update().get(pk=refund.invoice_id)
    receipt = _receipt(
        facility=facility, kind=Receipt.Kind.REFUND if of_bill else Receipt.Kind.DEPOSIT_REFUND, patient=refund.patient,
        invoice=refund.invoice, tenders=tenders, user=user, key=key, print_=print_, shift=shift, amount=amount, cash=cash,
        to_invoice=amount if of_bill else money.ZERO, to_deposit=money.ZERO if of_bill else amount, note=refund.reason, request=request)
    if not of_bill:
        DepositEntry.objects.create(facility=facility, patient=refund.patient, kind=DepositEntry.Kind.REFUNDED, amount=-amount,
                                    receipt=receipt, created_by=user)
    refund.status, refund.receipt = Refund.Status.PAID, receipt
    refund.save(update_fields=["status", "receipt"])
    return receipt, True
