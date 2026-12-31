import csv
import io
from datetime import date
from decimal import Decimal

from django.db.models import DecimalField, Q, Sum, Value
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import Account, DoctorPayoutStatement, FiscalPeriod, JournalEntry, JournalLine

ZERO = Decimal("0.00")
AMOUNT = DecimalField(max_digits=14, decimal_places=2)
POSTED_STATES = (JournalEntry.Status.POSTED, JournalEntry.Status.REVERSED)


def module_blocker(facility) -> str:
    open_periods = FiscalPeriod.objects.filter(facility=facility, status=FiscalPeriod.Status.OPEN).count()
    draft_journals = JournalEntry.objects.filter(facility=facility, status=JournalEntry.Status.DRAFT).count()
    draft_payouts = DoctorPayoutStatement.objects.filter(
        facility=facility, status=DoctorPayoutStatement.Status.DRAFT
    ).count()
    if open_periods or draft_journals or draft_payouts:
        return (
            f"Finance cannot be disabled while {open_periods} fiscal periods are open, "
            f"{draft_journals} draft journal entries and {draft_payouts} draft payouts exist."
        )
    return ""


def _posted_lines(facility, *, date_from: date | None = None, date_to: date | None = None, period_id=None):
    qs = JournalLine.objects.filter(entry__facility=facility, entry__status__in=POSTED_STATES)
    if date_from is not None:
        qs = qs.filter(entry__entry_date__gte=date_from)
    if date_to is not None:
        qs = qs.filter(entry__entry_date__lte=date_to)
    if period_id is not None:
        qs = qs.filter(entry__period_id=period_id)
    return qs


def trial_balance(facility, *, as_of_date: date | None = None, period_id=None) -> dict:
    lines = _posted_lines(facility, date_to=as_of_date, period_id=period_id)
    sums = {
        row["account_id"]: (row["debit_sum"], row["credit_sum"])
        for row in lines.values("account_id").annotate(
            debit_sum=Coalesce(Sum("debit"), Value(ZERO), output_field=AMOUNT),
            credit_sum=Coalesce(Sum("credit"), Value(ZERO), output_field=AMOUNT),
        )
    }
    rows = []
    total_debit = ZERO
    total_credit = ZERO
    for acc in Account.objects.filter(facility=facility).order_by("code"):
        d, c = sums.get(acc.pk, (ZERO, ZERO))
        if d == ZERO and c == ZERO and not acc.is_active:
            continue
        total_debit += d
        total_credit += c
        net = (d - c) if acc.account_type in (Account.AccountType.ASSET, Account.AccountType.EXPENSE) else (c - d)
        rows.append(
            {
                "account_id": str(acc.pk),
                "code": acc.code,
                "name": acc.name,
                "account_type": acc.account_type,
                "debit": str(d),
                "credit": str(c),
                "net_balance": str(net),
            }
        )
    return {
        "as_of_date": as_of_date.isoformat() if as_of_date else None,
        "period_id": str(period_id) if period_id else None,
        "total_debit": str(total_debit),
        "total_credit": str(total_credit),
        "is_balanced": total_debit == total_credit,
        "accounts": rows,
    }


def profit_and_loss(facility, date_from: date, date_to: date) -> dict:
    lines = _posted_lines(facility, date_from=date_from, date_to=date_to).filter(
        account__account_type__in=(Account.AccountType.REVENUE, Account.AccountType.EXPENSE)
    )
    sums = {
        row["account_id"]: (row["debit_sum"], row["credit_sum"])
        for row in lines.values("account_id").annotate(
            debit_sum=Coalesce(Sum("debit"), Value(ZERO), output_field=AMOUNT),
            credit_sum=Coalesce(Sum("credit"), Value(ZERO), output_field=AMOUNT),
        )
    }
    revenues, expenses = [], []
    total_rev, total_exp = ZERO, ZERO
    for acc in Account.objects.filter(
        facility=facility, account_type__in=(Account.AccountType.REVENUE, Account.AccountType.EXPENSE)
    ).order_by("code"):
        d, c = sums.get(acc.pk, (ZERO, ZERO))
        if acc.account_type == Account.AccountType.REVENUE:
            bal = c - d
            if bal != ZERO:
                revenues.append({"code": acc.code, "name": acc.name, "amount": str(bal)})
                total_rev += bal
        else:
            bal = d - c
            if bal != ZERO:
                expenses.append({"code": acc.code, "name": acc.name, "amount": str(bal)})
                total_exp += bal
    return {
        "date_from": date_from.isoformat(),
        "date_to": date_to.isoformat(),
        "revenues": revenues,
        "expenses": expenses,
        "total_revenue": str(total_rev),
        "total_expense": str(total_exp),
        "net_surplus": str(total_rev - total_exp),
    }


def balance_sheet(facility, *, as_of_date: date | None = None) -> dict:
    target = as_of_date or timezone.localdate()
    lines = _posted_lines(facility, date_to=target)
    sums = {
        row["account_id"]: (row["debit_sum"], row["credit_sum"])
        for row in lines.values("account_id").annotate(
            debit_sum=Coalesce(Sum("debit"), Value(ZERO), output_field=AMOUNT),
            credit_sum=Coalesce(Sum("credit"), Value(ZERO), output_field=AMOUNT),
        )
    }
    assets, liabilities, equity = [], [], []
    total_assets, total_liab, total_eq = ZERO, ZERO, ZERO
    retained_earnings = ZERO

    for acc in Account.objects.filter(facility=facility).order_by("code"):
        d, c = sums.get(acc.pk, (ZERO, ZERO))
        if acc.account_type == Account.AccountType.ASSET:
            bal = d - c
            if bal != ZERO:
                assets.append({"code": acc.code, "name": acc.name, "amount": str(bal)})
                total_assets += bal
        elif acc.account_type == Account.AccountType.LIABILITY:
            bal = c - d
            if bal != ZERO:
                liabilities.append({"code": acc.code, "name": acc.name, "amount": str(bal)})
                total_liab += bal
        elif acc.account_type == Account.AccountType.EQUITY:
            bal = c - d
            if bal != ZERO:
                equity.append({"code": acc.code, "name": acc.name, "amount": str(bal)})
                total_eq += bal
        elif acc.account_type == Account.AccountType.REVENUE:
            retained_earnings += c - d
        elif acc.account_type == Account.AccountType.EXPENSE:
            retained_earnings -= d - c

    total_eq_with_re = total_eq + retained_earnings
    return {
        "as_of_date": target.isoformat(),
        "assets": assets,
        "liabilities": liabilities,
        "equity": equity,
        "retained_earnings": str(retained_earnings),
        "total_assets": str(total_assets),
        "total_liabilities": str(total_liab),
        "total_equity": str(total_eq_with_re),
        "total_liabilities_and_equity": str(total_liab + total_eq_with_re),
        "is_balanced": total_assets == (total_liab + total_eq_with_re),
    }


def gl_export_rows(facility, *, date_from: date | None = None, date_to: date | None = None) -> list[dict]:
    lines = (
        _posted_lines(facility, date_from=date_from, date_to=date_to)
        .select_related("entry", "entry__period", "account")
        .order_by("entry__entry_date", "entry__number", "position")
    )
    return [
        {
            "journal_number": line.entry.number,
            "entry_date": line.entry.entry_date.isoformat(),
            "period": line.entry.period.name,
            "status": line.entry.status,
            "entry_description": line.entry.description,
            "source_module": line.entry.source_module,
            "source_type": line.entry.source_type,
            "source_id": line.entry.source_id,
            "account_code": line.account.code,
            "account_name": line.account.name,
            "line_description": line.description,
            "debit": str(line.debit),
            "credit": str(line.credit),
        }
        for line in lines
    ]


def gl_export_csv(rows: list[dict]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf)
    headers = [
        "journal_number",
        "entry_date",
        "period",
        "status",
        "entry_description",
        "source_module",
        "source_type",
        "source_id",
        "account_code",
        "account_name",
        "line_description",
        "debit",
        "credit",
    ]
    writer.writerow(headers)
    for r in rows:
        writer.writerow([r[h] for h in headers])
    return buf.getvalue()
