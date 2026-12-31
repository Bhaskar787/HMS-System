from collections import defaultdict
from datetime import date
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.billing.base import hold_modules
from apps.billing.models import CreditNote, Invoice, InvoiceLine, Receipt
from apps.billing.money import HUNDRED, ZERO, rounded
from apps.claims.models import RemittanceAdvice
from apps.core.audit import record_security_event
from apps.core.models import Department
from apps.core.modules import is_module_enabled
from apps.core.services import next_number
from apps.emr.models import Encounter
from apps.identity.models import PractitionerProfile
from apps.ot.models import Operation
from apps.scheduling.models import Appointment
from apps.stores.models import GoodsReceiptNote
from apps.stores.services import current_bs_fiscal_year

from .models import (
    Account,
    BankStatementLine,
    DoctorPayoutLine,
    DoctorPayoutStatement,
    DoctorShareRule,
    FiscalPeriod,
    JournalEntry,
    JournalLine,
    PostingRule,
)


class FinanceError(ValidationError):
    def __str__(self):
        return " ".join(self.messages)


class FinanceConflict(FinanceError):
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


def _req(value: str, msg: str) -> str:
    cleaned = (value or "").strip()
    if not cleaned:
        raise FinanceError(msg)
    return cleaned


def _number_for(facility, prefix: str, when: date | None = None) -> tuple[str, str]:
    fy = current_bs_fiscal_year(when)
    return f"{prefix}/{fy}/{next_number(facility.code, prefix, fy):05d}", fy


@transaction.atomic
def save_account(*, facility, code: str, name: str, account_type: str, parent_id=None,
                 is_active: bool = True, account_id=None, user, request=None) -> Account:
    hold_modules(facility, "finance")
    code_s = _req(code, "Account code is required.")
    name_s = _req(name, "Account name is required.")
    if account_type not in Account.AccountType.values:
        raise FinanceError("Select a valid account type.")
    parent = None
    if parent_id is not None:
        parent = Account.objects.filter(pk=parent_id, facility=facility).first()
        if parent is None:
            raise FinanceError("Parent account must belong to this facility.")
        if account_id and str(parent.pk) == str(account_id):
            raise FinanceError("An account cannot be its own parent.")
    if account_id is not None:
        row = Account.objects.select_for_update().filter(pk=account_id, facility=facility).first()
        if row is None:
            raise FinanceError("Account not found.")
        row.code = code_s
        row.name = name_s
        row.account_type = account_type
        row.parent = parent
        row.is_active = is_active
        row.save()
    else:
        row = Account.objects.create(
            facility=facility,
            code=code_s,
            name=name_s,
            account_type=account_type,
            parent=parent,
            is_active=is_active,
            created_by=user,
        )
    _audit(request, user, facility, "finance.account.saved", "account", row.pk, code=code_s)
    return row


@transaction.atomic
def create_fiscal_period(*, facility, name: str, fiscal_year: str, start_date: date, end_date: date,
                         user, request=None) -> FiscalPeriod:
    hold_modules(facility, "finance")
    if end_date < start_date:
        raise FinanceError("Period end date cannot be before start date.")
    overlap = FiscalPeriod.objects.select_for_update().filter(
        facility=facility, start_date__lte=end_date, end_date__gte=start_date
    ).exists()
    if overlap:
        raise FinanceConflict("Fiscal period dates overlap an existing period at this facility.")
    row = FiscalPeriod.objects.create(
        facility=facility,
        name=_req(name, "Period name is required."),
        fiscal_year=_req(fiscal_year, "Fiscal year is required."),
        start_date=start_date,
        end_date=end_date,
        status=FiscalPeriod.Status.OPEN,
        created_by=user,
    )
    _audit(request, user, facility, "finance.period.created", "fiscal_period", row.pk, name=row.name)
    return row


@transaction.atomic
def close_fiscal_period(*, facility, period_id, user, request=None) -> FiscalPeriod:
    hold_modules(facility, "finance")
    period = FiscalPeriod.objects.select_for_update().filter(pk=period_id, facility=facility).first()
    if period is None:
        raise FinanceError("Fiscal period not found.")
    if period.status == FiscalPeriod.Status.CLOSED:
        raise FinanceConflict("This fiscal period is already closed.")
    if JournalEntry.objects.filter(period=period, status=JournalEntry.Status.DRAFT).exists():
        raise FinanceConflict("Post or discard all draft journal entries in this period before closing it.")
    period.status = FiscalPeriod.Status.CLOSED
    period.closed_at = timezone.now()
    period.closed_by = user
    period.save()
    _audit(request, user, facility, "finance.period.closed", "fiscal_period", period.pk, name=period.name)
    return period


@transaction.atomic
def save_posting_rule(*, facility, source_type: str, match_key: str, debit_account_id, credit_account_id,
                      description_template: str = "", is_active: bool = True, user, request=None) -> PostingRule:
    hold_modules(facility, "finance")
    if source_type not in PostingRule.SourceType.values:
        raise FinanceError("Select a valid source type.")
    key = _req(match_key or "*", "Match key is required.")
    debit = Account.objects.filter(pk=debit_account_id, facility=facility, is_active=True).first()
    credit = Account.objects.filter(pk=credit_account_id, facility=facility, is_active=True).first()
    if debit is None or credit is None:
        raise FinanceError("Select active debit and credit accounts belonging to this facility.")
    if debit.pk == credit.pk:
        raise FinanceError("Debit and credit accounts must be different.")
    row, _ = PostingRule.objects.update_or_create(
        facility=facility,
        source_type=source_type,
        match_key=key,
        defaults={
            "tenant": facility.tenant,
            "debit_account": debit,
            "credit_account": credit,
            "description_template": (description_template or "").strip(),
            "is_active": is_active,
            "created_by": user,
        },
    )
    _audit(request, user, facility, "finance.posting_rule.saved", "posting_rule", row.pk, source_type=source_type, key=key)
    return row


def _open_period_for(facility, entry_date: date, *, lock: bool = True) -> FiscalPeriod:
    qs = FiscalPeriod.objects.filter(facility=facility, start_date__lte=entry_date, end_date__gte=entry_date)
    if lock:
        qs = qs.select_for_update()
    period = qs.first()
    if period is None:
        raise FinanceError(f"No fiscal period configured covering {entry_date.isoformat()}.")
    if period.status != FiscalPeriod.Status.OPEN:
        raise FinanceConflict(f"Fiscal period '{period.name}' is closed and cannot accept postings.")
    return period


def _validate_lines(facility, lines: list[dict]) -> tuple[list[dict], Decimal, Decimal]:
    if len(lines) < 2:
        raise FinanceError("A journal entry requires at least two lines.")
    acc_ids = [item["account_id"] for item in lines]
    accounts = {
        a.pk: a for a in Account.objects.filter(pk__in=acc_ids, facility=facility, is_active=True)
    }
    if len(accounts) != len(set(acc_ids)):
        raise FinanceError("Every line must use an active account of this facility.")
    cleaned = []
    total_debit = ZERO
    total_credit = ZERO
    for idx, item in enumerate(lines, start=1):
        d = rounded(item.get("debit") or ZERO)
        c = rounded(item.get("credit") or ZERO)
        if d < ZERO or c < ZERO or (d > ZERO and c > ZERO) or (d == ZERO and c == ZERO):
            raise FinanceError("Each journal line must have either a positive debit or a positive credit (never both).")
        total_debit += d
        total_credit += c
        cleaned.append(
            {
                "position": idx,
                "account": accounts[item["account_id"]],
                "description": (item.get("description") or "").strip(),
                "debit": d,
                "credit": c,
            }
        )
    if total_debit <= ZERO or total_debit != total_credit:
        raise FinanceError(f"Journal entry is unbalanced: debits ({total_debit}) must equal credits ({total_credit}).")
    return cleaned, total_debit, total_credit


@transaction.atomic
def create_journal_entry(*, facility, entry_date: date, description: str, lines: list[dict],
                         post_now: bool = False, source_module: str = "", source_type: str = "",
                         source_id: str = "", reversal_of=None, user, request=None) -> JournalEntry:
    hold_modules(facility, "finance")
    period = _open_period_for(facility, entry_date, lock=True)
    cleaned, total_debit, total_credit = _validate_lines(facility, lines)
    desc = _req(description, "Journal description is required.")
    entry = JournalEntry.objects.create(
        facility=facility,
        period=period,
        entry_date=entry_date,
        description=desc,
        status=JournalEntry.Status.DRAFT,
        source_module=source_module,
        source_type=source_type,
        source_id=source_id,
        reversal_of=reversal_of,
        total_debit=total_debit,
        total_credit=total_credit,
        created_by=user,
    )
    JournalLine.objects.bulk_create([
        JournalLine(
            tenant=facility.tenant,
            facility=facility,
            entry=entry,
            created_by=user,
            **line,
        )
        for line in cleaned
    ])
    if post_now:
        return post_journal_entry(facility=facility, entry_id=entry.pk, user=user, request=request)
    _audit(request, user, facility, "finance.journal.created", "journal_entry", entry.pk)
    return entry


@transaction.atomic
def post_journal_entry(*, facility, entry_id, user, request=None) -> JournalEntry:
    hold_modules(facility, "finance")
    entry = JournalEntry.objects.select_for_update().filter(pk=entry_id, facility=facility).first()
    if entry is None:
        raise FinanceError("Journal entry not found.")
    if entry.status != JournalEntry.Status.DRAFT:
        raise FinanceConflict("Only draft journal entries can be posted.")
    period = _open_period_for(facility, entry.entry_date, lock=True)
    entry.period = period
    lines = list(entry.lines.all())
    if len(lines) < 2:
        raise FinanceError("A journal entry requires at least two lines.")
    total_debit = sum((l.debit for l in lines), ZERO)
    total_credit = sum((l.credit for l in lines), ZERO)
    if total_debit <= ZERO or total_debit != total_credit:
        raise FinanceError("Journal entry must be balanced before posting.")
    entry.number, entry.fiscal_year = _number_for(facility, "JRN", entry.entry_date)
    entry.total_debit = total_debit
    entry.total_credit = total_credit
    entry.status = JournalEntry.Status.POSTED
    entry.posted_at = timezone.now()
    entry.posted_by = user
    entry.save()
    _audit(request, user, facility, "finance.journal.posted", "journal_entry", entry.pk, number=entry.number)
    return entry


@transaction.atomic
def reverse_journal_entry(*, facility, entry_id, reversal_date: date | None = None, reason: str = "",
                          user, request=None) -> JournalEntry:
    hold_modules(facility, "finance")
    entry = JournalEntry.objects.select_for_update().filter(pk=entry_id, facility=facility).first()
    if entry is None:
        raise FinanceError("Journal entry not found.")
    if entry.status != JournalEntry.Status.POSTED:
        raise FinanceConflict("Only posted journal entries can be reversed.")
    rev_date = reversal_date or timezone.localdate()
    why = _req(reason, "Provide a reason for reversing this journal entry.")
    lines = [
        {
            "account_id": l.account_id,
            "description": f"Reversal: {l.description}" if l.description else f"Reversal of {entry.number}",
            "debit": l.credit,
            "credit": l.debit,
        }
        for l in entry.lines.all()
    ]
    rev_entry = create_journal_entry(
        facility=facility,
        entry_date=rev_date,
        description=f"Reversal of {entry.number}: {why}",
        lines=lines,
        post_now=True,
        reversal_of=entry,
        user=user,
        request=request,
    )
    entry.status = JournalEntry.Status.REVERSED
    entry.save(update_fields=["status", "updated_at"])
    _audit(request, user, facility, "finance.journal.reversed", "journal_entry", entry.pk, reversal=rev_entry.number)
    return rev_entry


@transaction.atomic
def sync_ledger(*, facility, date_from: date, date_to: date, user, request=None) -> dict:
    """Idempotent auto-posting from billing, claims, and stores into the General Ledger."""
    hold_modules(facility, "finance")
    if date_to < date_from:
        raise FinanceError("End date cannot be before start date.")

    rules = {
        (r.source_type, r.match_key): r
        for r in PostingRule.objects.filter(facility=facility, is_active=True).select_related(
            "debit_account", "credit_account"
        )
    }

    def find_rule(source_type: str, key: str) -> PostingRule | None:
        return rules.get((source_type, key)) or rules.get((source_type, "*"))

    posted_numbers = []
    skipped_existing = 0
    unmapped = []
    skipped_periods = []

    def try_post(source_module: str, source_type: str, source_id: str, doc_date: date, desc: str, line_items: list[dict]):
        nonlocal skipped_existing
        if JournalEntry.objects.select_for_update().filter(
            facility=facility, source_module=source_module, source_type=source_type, source_id=source_id
        ).exists():
            skipped_existing += 1
            return
        period = FiscalPeriod.objects.select_for_update().filter(
            facility=facility, start_date__lte=doc_date, end_date__gte=doc_date
        ).first()
        if period is None or period.status != FiscalPeriod.Status.OPEN:
            skipped_periods.append({"source_type": source_type, "source_id": source_id, "date": doc_date.isoformat()})
            return
        try:
            with transaction.atomic():
                je = create_journal_entry(
                    facility=facility,
                    entry_date=doc_date,
                    description=desc,
                    lines=line_items,
                    post_now=True,
                    source_module=source_module,
                    source_type=source_type,
                    source_id=source_id,
                    user=user,
                    request=request,
                )
            posted_numbers.append(je.number)
        except IntegrityError:
            skipped_existing += 1

    # 1. Billing finalised invoices, credit notes, receipts
    if is_module_enabled(facility, "billing"):
        for inv in Invoice.objects.filter(
            facility=facility,
            status=Invoice.Status.FINALISED,
            finalised_at__date__gte=date_from,
            finalised_at__date__lte=date_to,
        ).prefetch_related("lines"):
            if inv.total <= ZERO:
                continue
            by_head = defaultdict(Decimal)
            for line in inv.lines.all():
                by_head[line.head] += line.total
            je_lines = []
            missing = False
            for head, amt in by_head.items():
                if amt <= ZERO:
                    continue
                rule = find_rule(PostingRule.SourceType.BILLING_INVOICE, head)
                if rule is None:
                    unmapped.append({"source_type": "billing_invoice", "key": head, "reference": inv.number})
                    missing = True
                    break
                je_lines.append({"account_id": rule.debit_account_id, "description": f"{inv.number} ({head})", "debit": amt, "credit": ZERO})
                je_lines.append({"account_id": rule.credit_account_id, "description": f"{inv.number} ({head})", "debit": ZERO, "credit": amt})
            if not missing and je_lines:
                try_post(
                    "billing",
                    "invoice",
                    str(inv.pk),
                    inv.finalised_at.date(),
                    f"Invoice {inv.number}",
                    je_lines,
                )

        for cn in CreditNote.objects.filter(
            facility=facility,
            created_at__date__gte=date_from,
            created_at__date__lte=date_to,
        ).select_related("invoice").prefetch_related("lines__invoice_line"):
            if cn.total <= ZERO:
                continue
            by_head = defaultdict(Decimal)
            for cl in cn.lines.all():
                by_head[cl.invoice_line.head] += cl.total
            je_lines = []
            missing = False
            for head, amt in by_head.items():
                if amt <= ZERO:
                    continue
                rule = find_rule(PostingRule.SourceType.BILLING_CREDIT_NOTE, head)
                if rule is None:
                    unmapped.append({"source_type": "billing_credit_note", "key": head, "reference": cn.number})
                    missing = True
                    break
                je_lines.append({"account_id": rule.debit_account_id, "description": f"{cn.number} ({head})", "debit": amt, "credit": ZERO})
                je_lines.append({"account_id": rule.credit_account_id, "description": f"{cn.number} ({head})", "debit": ZERO, "credit": amt})
            if not missing and je_lines:
                try_post(
                    "billing",
                    "credit_note",
                    str(cn.pk),
                    cn.created_at.date(),
                    f"Credit note {cn.number} ({cn.invoice.number})",
                    je_lines,
                )

        for rct in Receipt.objects.filter(
            facility=facility,
            created_at__date__gte=date_from,
            created_at__date__lte=date_to,
        ).prefetch_related("tenders"):
            st = (
                PostingRule.SourceType.BILLING_REFUND
                if rct.kind in Receipt.OUT
                else PostingRule.SourceType.BILLING_RECEIPT
            )
            je_lines = []
            missing = False
            for t in rct.tenders.all():
                rule = find_rule(st, t.method)
                if rule is None:
                    unmapped.append({"source_type": st, "key": t.method, "reference": rct.number})
                    missing = True
                    break
                je_lines.append({"account_id": rule.debit_account_id, "description": f"{rct.number} ({t.method})", "debit": t.amount, "credit": ZERO})
                je_lines.append({"account_id": rule.credit_account_id, "description": f"{rct.number} ({t.method})", "debit": ZERO, "credit": t.amount})
            if not missing and je_lines:
                try_post(
                    "billing",
                    "receipt",
                    str(rct.pk),
                    rct.created_at.date(),
                    f"Receipt {rct.number} ({rct.get_kind_display()})",
                    je_lines,
                )

    # 2. Claims remittances
    if is_module_enabled(facility, "claims"):
        for rem in RemittanceAdvice.objects.filter(
            facility=facility,
            received_date__gte=date_from,
            received_date__lte=date_to,
        ).select_related("payer"):
            if rem.net_received <= ZERO:
                continue
            rule = find_rule(PostingRule.SourceType.CLAIMS_REMITTANCE, rem.payer.code)
            if rule is None:
                unmapped.append({"source_type": "claims_remittance", "key": rem.payer.code, "reference": rem.advice_number})
                continue
            je_lines = [
                {"account_id": rule.debit_account_id, "description": f"Remittance {rem.advice_number}", "debit": rem.net_received, "credit": ZERO},
                {"account_id": rule.credit_account_id, "description": f"Remittance {rem.advice_number}", "debit": ZERO, "credit": rem.net_received},
            ]
            try_post(
                "claims",
                "remittance",
                str(rem.pk),
                rem.received_date,
                f"Insurance remittance {rem.advice_number} ({rem.payer.name})",
                je_lines,
            )

    # 3. Stores received GRNs
    if is_module_enabled(facility, "stores"):
        for grn in GoodsReceiptNote.objects.filter(
            facility=facility,
            qc_passed=True,
            received_at__date__gte=date_from,
            received_at__date__lte=date_to,
        ).prefetch_related("lines__item"):
            by_cat = defaultdict(Decimal)
            for line in grn.lines.all():
                amt = rounded(line.qty_received * line.unit_cost)
                by_cat[line.item.category] += amt
            je_lines = []
            missing = False
            for cat, amt in by_cat.items():
                if amt <= ZERO:
                    continue
                rule = find_rule(PostingRule.SourceType.STORES_GRN, cat)
                if rule is None:
                    unmapped.append({"source_type": "stores_grn", "key": cat, "reference": grn.grn_number})
                    missing = True
                    break
                je_lines.append({"account_id": rule.debit_account_id, "description": f"{grn.grn_number} ({cat})", "debit": amt, "credit": ZERO})
                je_lines.append({"account_id": rule.credit_account_id, "description": f"{grn.grn_number} ({cat})", "debit": ZERO, "credit": amt})
            if not missing and je_lines:
                try_post(
                    "stores",
                    "grn",
                    str(grn.pk),
                    grn.received_at.date(),
                    f"Stores GRN {grn.grn_number}",
                    je_lines,
                )

    _audit(request, user, facility, "finance.ledger.synced", "journal_entry", facility.pk, posted=len(posted_numbers))
    return {
        "posted_count": len(posted_numbers),
        "posted_numbers": posted_numbers,
        "skipped_existing": skipped_existing,
        "unmapped": unmapped,
        "skipped_periods": skipped_periods,
    }


@transaction.atomic
def create_bank_statement_line(*, facility, account_id, statement_date: date, reference: str,
                               amount: Decimal, description: str = "", user, request=None) -> BankStatementLine:
    hold_modules(facility, "finance")
    account = Account.objects.filter(
        pk=account_id, facility=facility, account_type=Account.AccountType.ASSET, is_active=True
    ).first()
    if account is None:
        raise FinanceError("Choose an active asset/bank GL account at this facility.")
    amt = rounded(amount)
    if amt == ZERO:
        raise FinanceError("Bank statement line amount cannot be zero.")
    row = BankStatementLine.objects.create(
        facility=facility,
        account=account,
        statement_date=statement_date,
        reference=_req(reference, "Statement reference is required."),
        description=(description or "").strip(),
        amount=amt,
        status=BankStatementLine.Status.UNMATCHED,
        created_by=user,
    )
    _audit(request, user, facility, "finance.bank_line.created", "bank_statement_line", row.pk, reference=row.reference)
    return row


@transaction.atomic
def reconcile_bank_line(*, facility, line_id, receipt_id=None, remittance_id=None, journal_id=None,
                        ignore: bool = False, user, request=None) -> BankStatementLine:
    hold_modules(facility, "finance")
    line = BankStatementLine.objects.select_for_update().filter(pk=line_id, facility=facility).first()
    if line is None:
        raise FinanceError("Bank statement line not found.")
    if line.status != BankStatementLine.Status.UNMATCHED:
        raise FinanceConflict("This bank statement line has already been reconciled.")
    if ignore:
        line.status = BankStatementLine.Status.IGNORED
        line.matched_by = user
        line.matched_at = timezone.now()
        line.save()
        return line

    targets = [x for x in (receipt_id, remittance_id, journal_id) if x is not None]
    if len(targets) != 1:
        raise FinanceError("Select exactly one receipt, remittance advice, or journal entry to match.")
    if receipt_id is not None:
        rct = Receipt.objects.filter(pk=receipt_id, facility=facility).first()
        if rct is None:
            raise FinanceError("Receipt not found at this facility.")
        line.matched_receipt = rct
    elif remittance_id is not None:
        rem = RemittanceAdvice.objects.filter(pk=remittance_id, facility=facility).first()
        if rem is None:
            raise FinanceError("Remittance advice not found at this facility.")
        line.matched_remittance = rem
    elif journal_id is not None:
        je = JournalEntry.objects.filter(pk=journal_id, facility=facility, status=JournalEntry.Status.POSTED).first()
        if je is None:
            raise FinanceError("Posted journal entry not found at this facility.")
        line.matched_journal = je
    line.status = BankStatementLine.Status.MATCHED
    line.matched_by = user
    line.matched_at = timezone.now()
    line.save()
    _audit(request, user, facility, "finance.bank_line.matched", "bank_statement_line", line.pk, reference=line.reference)
    return line


@transaction.atomic
def save_doctor_share_rule(*, facility, practitioner_id=None, department_id=None, service_head: str = "",
                           share_type: str = "percent", share_value: Decimal, tds_percent: Decimal = ZERO,
                           effective_from: date, is_active: bool = True, user, request=None) -> DoctorShareRule:
    hold_modules(facility, "finance")
    practitioner = None
    if practitioner_id is not None:
        practitioner = PractitionerProfile.objects.filter(
            pk=practitioner_id, staff__facility=facility
        ).first()
        if practitioner is None:
            raise FinanceError("Practitioner does not belong to this facility.")
    department = None
    if department_id is not None:
        department = Department.objects.filter(pk=department_id, facility=facility).first()
        if department is None:
            raise FinanceError("Department does not belong to this facility.")
    if share_type not in DoctorShareRule.ShareType.values:
        raise FinanceError("Share type must be percent or flat.")
    val = rounded(share_value)
    tds = rounded(tds_percent)
    if val < ZERO or (share_type == DoctorShareRule.ShareType.PERCENT and val > HUNDRED):
        raise FinanceError("Invalid share value.")
    if tds < ZERO or tds > HUNDRED:
        raise FinanceError("TDS percent must be between 0 and 100.")
    row = DoctorShareRule.objects.create(
        facility=facility,
        practitioner=practitioner,
        department=department,
        service_head=(service_head or "").strip(),
        share_type=share_type,
        share_value=val,
        tds_percent=tds,
        effective_from=effective_from,
        is_active=is_active,
        created_by=user,
    )
    _audit(request, user, facility, "finance.share_rule.created", "doctor_share_rule", row.pk)
    return row


def _practitioner_for_line(facility, line: InvoiceLine):
    charge = line.charge
    if charge.source_module == "emr":
        enc = Encounter.objects.filter(pk=charge.source_id, facility=facility).select_related("practitioner").first()
        if enc and enc.practitioner_id:
            return enc.practitioner
    elif charge.source_module == "ot":
        op = Operation.objects.filter(pk=charge.source_id, facility=facility).select_related("surgeon").first()
        if op and op.surgeon_id:
            return op.surgeon
    elif charge.source_module in ("scheduling", "appointments"):
        appt = Appointment.objects.filter(pk=charge.source_id, facility=facility).select_related("practitioner").first()
        if appt and appt.practitioner_id:
            return appt.practitioner
    if line.invoice.admission_id and line.invoice.admission.admitting_doctor_id:
        return line.invoice.admission.admitting_doctor
    enc = (
        Encounter.objects.filter(
            facility=facility,
            patient_id=line.invoice.patient_id,
            opened_at__date__lte=charge.occurred_at.date(),
            practitioner__isnull=False,
        )
        .select_related("practitioner")
        .order_by("-opened_at")
        .first()
    )
    return enc.practitioner if enc else None


def _pick_share_rule(rules: list[DoctorShareRule], practitioner: PractitionerProfile, head: str, on_date: date):
    dept_id = practitioner.staff.department_id
    candidates = [
        r for r in rules
        if r.effective_from <= on_date
        and (r.practitioner_id is None or r.practitioner_id == practitioner.pk)
        and (r.department_id is None or r.department_id == dept_id)
        and (r.service_head == "" or r.service_head == head)
    ]
    if not candidates:
        return None
    candidates.sort(
        key=lambda r: (
            1 if r.practitioner_id == practitioner.pk else 0,
            1 if r.department_id == dept_id else 0,
            1 if r.service_head == head else 0,
            r.effective_from,
            r.created_at,
        ),
        reverse=True,
    )
    return candidates[0]


@transaction.atomic
def generate_doctor_payout(*, facility, practitioner_id, period_start: date, period_end: date,
                           user, request=None) -> DoctorPayoutStatement:
    hold_modules(facility, "finance", "billing")
    if period_end < period_start:
        raise FinanceError("Period end date cannot be before period start date.")
    practitioner = PractitionerProfile.objects.select_for_update().select_related("staff").filter(
        pk=practitioner_id, staff__facility=facility
    ).first()
    if practitioner is None:
        raise FinanceError("Select a practitioner at this facility.")

    rules = list(
        DoctorShareRule.objects.filter(
            facility=facility, is_active=True, effective_from__lte=period_end
        ).filter(Q(practitioner=practitioner) | Q(practitioner__isnull=True))
    )
    if not rules:
        raise FinanceError("No active doctor share rules configured for this practitioner.")

    candidate_lines = list(
        InvoiceLine.objects.select_for_update(of=("self",))
        .filter(
            facility=facility,
            invoice__status=Invoice.Status.FINALISED,
            invoice__finalised_at__date__gte=period_start,
            invoice__finalised_at__date__lte=period_end,
            doctor_payout_line__isnull=True,
        )
        .select_related("invoice__admission__admitting_doctor", "charge")
        .prefetch_related("credits")
        .order_by("invoice__finalised_at", "position")
    )

    payout_lines = []
    gross_billed = ZERO
    total_share = ZERO
    total_tds = ZERO
    total_net = ZERO

    for inv_line in candidate_lines:
        doc = _practitioner_for_line(facility, inv_line)
        if doc is None or doc.pk != practitioner.pk:
            continue
        credited_net = sum((c.net for c in inv_line.credits.all()), ZERO)
        base = max(inv_line.net - credited_net, ZERO)
        if base <= ZERO:
            continue
        rule = _pick_share_rule(rules, practitioner, inv_line.head, inv_line.invoice.finalised_at.date())
        if rule is None:
            continue
        if rule.share_type == DoctorShareRule.ShareType.PERCENT:
            share = rounded(base * rule.share_value / HUNDRED)
        else:
            share = min(rule.share_value, base)
        tds = rounded(share * rule.tds_percent / HUNDRED)
        net = share - tds
        gross_billed += base
        total_share += share
        total_tds += tds
        total_net += net
        payout_lines.append((inv_line, rule, base, share, tds, net))

    if not payout_lines:
        raise FinanceError("No eligible un-paid invoice lines found for this practitioner and period.")

    number, fy = _number_for(facility, "PAY", period_end)
    statement = DoctorPayoutStatement.objects.create(
        facility=facility,
        number=number,
        fiscal_year=fy,
        practitioner=practitioner,
        period_start=period_start,
        period_end=period_end,
        status=DoctorPayoutStatement.Status.DRAFT,
        gross_billed=gross_billed,
        doctor_share=total_share,
        tds_amount=total_tds,
        net_payable=total_net,
        created_by=user,
    )
    try:
        DoctorPayoutLine.objects.bulk_create([
            DoctorPayoutLine(
                tenant=facility.tenant,
                facility=facility,
                statement=statement,
                invoice=inv_line.invoice,
                invoice_line=inv_line,
                rule=rule,
                base_amount=base,
                share_amount=share,
                tds_amount=tds,
                net_payable=net,
                created_by=user,
            )
            for inv_line, rule, base, share, tds, net in payout_lines
        ])
    except IntegrityError as exc:
        raise FinanceConflict("Some invoice lines were claimed by another concurrent payout statement.") from exc

    _audit(request, user, facility, "finance.payout.generated", "doctor_payout_statement", statement.pk, number=number)
    return statement


@transaction.atomic
def approve_doctor_payout(*, facility, statement_id, post_to_gl: bool = False,
                          expense_account_id=None, payable_account_id=None, tds_account_id=None,
                          entry_date: date | None = None, user, request=None) -> DoctorPayoutStatement:
    hold_modules(facility, "finance")
    statement = DoctorPayoutStatement.objects.select_for_update().select_related("practitioner__staff").filter(
        pk=statement_id, facility=facility
    ).first()
    if statement is None:
        raise FinanceError("Doctor payout statement not found.")
    if statement.status != DoctorPayoutStatement.Status.DRAFT:
        raise FinanceConflict("This payout statement has already been approved.")
    if statement.created_by_id == user.pk:
        raise FinanceError("Segregation of duties: another authorised person must approve a payout you generated.")

    statement.approved_by = user
    statement.approved_at = timezone.now()
    if post_to_gl:
        if not expense_account_id or not payable_account_id:
            raise FinanceError("Select doctor share expense and payable accounts to post to GL.")
        if statement.tds_amount > ZERO and not tds_account_id:
            raise FinanceError("Select a TDS payable account because TDS is withheld.")
        je_lines = [
            {
                "account_id": expense_account_id,
                "description": f"Doctor share {statement.number} ({statement.practitioner.staff.full_name})",
                "debit": statement.doctor_share,
                "credit": ZERO,
            },
            {
                "account_id": payable_account_id,
                "description": f"Net payable {statement.number}",
                "debit": ZERO,
                "credit": statement.net_payable,
            },
        ]
        if statement.tds_amount > ZERO:
            je_lines.append(
                {
                    "account_id": tds_account_id,
                    "description": f"TDS withheld {statement.number}",
                    "debit": ZERO,
                    "credit": statement.tds_amount,
                }
            )
        je = create_journal_entry(
            facility=facility,
            entry_date=entry_date or statement.period_end,
            description=f"Doctor payout {statement.number} - {statement.practitioner.staff.full_name}",
            lines=je_lines,
            post_now=True,
            source_module="finance",
            source_type="doctor_payout",
            source_id=str(statement.pk),
            user=user,
            request=request,
        )
        statement.journal_entry = je
        statement.status = DoctorPayoutStatement.Status.POSTED
    else:
        statement.status = DoctorPayoutStatement.Status.APPROVED
    statement.save()
    _audit(request, user, facility, "finance.payout.approved", "doctor_payout_statement", statement.pk, number=statement.number)
    return statement
