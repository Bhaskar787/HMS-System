"""Prices and hospital choices: who may change what, and what a charge costs."""
from collections import Counter, defaultdict
from dataclasses import dataclass
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from . import money
from .base import BillingConflict, BillingError, audit
from .models import BillingSettings, Invoice, PackageItem, Payer, ServiceItem, ServicePrice, TaxRate


def current_settings(facility) -> BillingSettings | None:
    return BillingSettings.objects.filter(facility=facility).select_related("medicine_tax").first()


# ---------------------------------------------------------------- what a charge costs

@dataclass
class Quote:
    head: str
    unit_price: Decimal | None = None
    tax: TaxRate | None = None
    problem: str = ""


class PriceBook:
    """One facility's prices, loaded once and asked many times."""

    def __init__(self, facility):
        self.facility = facility
        self.settings = current_settings(facility)
        self.services = {row.code: row for row in ServiceItem.objects.filter(facility=facility).select_related("tax")}
        self.prices = defaultdict(list)
        for row in ServicePrice.objects.filter(facility=facility):  # newest first
            self.prices[row.service_id, row.payer_id].append(row)
        self.packages = defaultdict(list)
        for row in PackageItem.objects.filter(facility=facility).select_related("service"):
            self.packages[row.package_id].append(row)

    def price(self, service, payer_id=None, day=None) -> Decimal | None:
        """The payer's price on that day, else the general one, else None."""
        day = day or timezone.localdate()
        for scope in ([payer_id] if payer_id else []) + [None]:
            row = next((row for row in self.prices[service.pk, scope] if row.effective_from <= day), None)
            if row is not None and row.amount is not None:
                return row.amount
        return None

    def quote(self, charge, payer_id=None) -> Quote:
        """A missing price or tax decision is a problem to solve, never a zero."""
        service, medicine = self.services.get(charge.service_code), charge.source_module == "pharmacy"
        quote = Quote(head=service.head if service else "medicine" if medicine else "other",
                      unit_price=charge.unit_price, tax=service.tax if service else None)
        if charge.unit_price is None:
            if service is not None:
                quote.unit_price = self.price(service, payer_id, timezone.localdate(charge.occurred_at))
            if quote.unit_price is None:
                quote.problem = f"No price is set for {charge.service_code}."
        elif service is None and medicine:
            if self.settings is None:
                quote.problem = "Save the billing rules first: they say how medicines are taxed."
            else:
                quote.tax = self.settings.medicine_tax
        elif service is None:
            quote.problem = f"Add {charge.service_code} to the price list first, to say how it is taxed."
        return quote

    def lines(self, charges, *, payer_id=None, discount_kind="", discount_value=money.ZERO) -> tuple[list[dict], dict]:
        """Invoice lines for these charges, and their totals."""
        allowance, rows = Counter(), []
        for charge in charges:
            service = self.services.get(charge.service_code)
            for item in self.packages[service.pk] if service else ():
                allowance[item.service.code] += item.quantity * charge.quantity
        for position, charge in enumerate(charges, start=1):
            quote = self.quote(charge, payer_id)
            covered = min(allowance[charge.service_code], charge.quantity)
            allowance[charge.service_code] -= covered
            if covered == charge.quantity:
                quote.unit_price, quote.problem = quote.unit_price or money.ZERO, ""
            rows.append({
                "charge": charge, "position": position, "code": charge.service_code, "description": charge.description,
                "head": quote.head, "quantity": charge.quantity, "covered": Decimal(covered), "unit_price": quote.unit_price,
                "problem": quote.problem, "gross": money.rounded((quote.unit_price or 0) * (charge.quantity - covered)),
                "tax_name": quote.tax.name if quote.tax else "", "tax_rate": quote.tax.rate if quote.tax else money.ZERO,
                "tax_inclusive": bool(quote.tax and quote.tax.is_inclusive)})
        gross = sum((row["gross"] for row in rows), money.ZERO)
        discount = money.rounded(gross * discount_value / 100) if discount_kind == Invoice.DiscountKind.PERCENT \
            else min(discount_value, gross)
        for row, part in zip(rows, money.share(discount, [row["gross"] for row in rows])):
            row["discount"] = part
            row["net"], row["tax"] = money.tax_split(row["gross"] - part, row["tax_rate"], row["tax_inclusive"])
            row["total"] = row["net"] + row["tax"]

        def total(name, taxed_only=False):
            return sum((row[name] for row in rows if row["tax_rate"] or not taxed_only), money.ZERO)

        return rows, {"gross": gross, "discount": discount, "taxable": total("net", taxed_only=True), "tax": total("tax"),
                      "total": total("total")}


# ---------------------------------------------------------------- changing prices and rules

def _own(model, facility, pk, label):
    if pk is None:
        return None
    row = model.objects.filter(pk=pk, facility=facility).first()
    if row is None:
        raise BillingError(f"Choose a {label} of this facility.")
    return row


def _active_tax(facility, tax_id):
    tax = _own(TaxRate, facility, tax_id, "tax")
    if tax is not None and not tax.is_active:
        raise BillingError("This tax is retired. Choose another one.")
    return tax


@transaction.atomic
def save_settings(*, facility, user, medicine_tax_id, request=None, **fields) -> BillingSettings:
    row = BillingSettings.objects.create(
        facility=facility, created_by=user, medicine_tax=_active_tax(facility, medicine_tax_id), **fields)
    audit(request, user, facility, "billing.settings.saved", "billing_settings", row.pk,
          discount_limit_percent=str(row.discount_limit_percent), refund_limit=str(row.refund_limit))
    return row


@transaction.atomic
def add_tax(*, facility, user, request=None, **fields) -> TaxRate:
    row = TaxRate.objects.create(facility=facility, created_by=user, **fields)
    audit(request, user, facility, "billing.tax.added", "tax_rate", row.pk, rate=str(row.rate), inclusive=row.is_inclusive)
    return row


@transaction.atomic
def retire_tax(*, facility, tax_id, user, request=None) -> TaxRate:
    row = TaxRate.objects.select_for_update().get(pk=tax_id, facility=facility)
    settings = current_settings(facility)
    if ServiceItem.objects.filter(tax=row).exists() or (settings and settings.medicine_tax_id == row.pk):
        raise BillingConflict("This tax is still used by services or medicines. Change them first.")
    row.is_active = False
    row.save(update_fields=["is_active"])
    audit(request, user, facility, "billing.tax.retired", "tax_rate", row.pk)
    return row


def _create(model, message, **fields):
    try:
        with transaction.atomic():
            return model.objects.create(**fields)
    except IntegrityError as problem:
        raise BillingConflict(message) from problem


@transaction.atomic
def save_payer(*, facility, user, payer_id=None, request=None, **fields) -> Payer:
    if payer_id is None:
        row = _create(Payer, "This payer code is already used.", facility=facility, created_by=user, **fields)
    else:
        row = Payer.objects.select_for_update().get(pk=payer_id, facility=facility)
        fields.pop("code", None)
        for name, value in fields.items():
            setattr(row, name, value)
        row.save()
    audit(request, user, facility, "billing.payer.saved", "payer", row.pk, active=row.is_active)
    return row


@transaction.atomic
def save_service(*, facility, user, service_id=None, request=None, **fields) -> ServiceItem:
    """Add or change a service. The code stays, because waiting charges carry it."""
    if "tax_id" in fields:
        fields["tax"] = _active_tax(facility, fields.pop("tax_id"))
    if service_id is None:
        price = fields.pop("price", None)
        effective_from = fields.pop("effective_from", None)
        row = _create(ServiceItem, "This service code is already on the price list.", facility=facility, created_by=user, **fields)
        if price is not None:
            set_price(facility=facility, service_id=row.pk, amount=price, effective_from=effective_from, user=user, request=request)
    else:
        row = ServiceItem.objects.select_for_update().get(pk=service_id, facility=facility)
        for name in ("code", "price", "effective_from"):
            fields.pop(name, None)
        for name, value in fields.items():
            setattr(row, name, value)
        row.save()
    audit(request, user, facility, "billing.service.saved", "service_item", row.pk, code=row.code, active=row.is_active,
          tax=str(row.tax_id or ""))
    return row


@transaction.atomic
def set_price(*, facility, service_id, amount, user, payer_id=None, effective_from=None, request=None) -> ServicePrice:
    service = _own(ServiceItem, facility, service_id, "service")
    row = ServicePrice.objects.create(
        facility=facility, service=service, payer=_own(Payer, facility, payer_id, "payer"), amount=amount,
        effective_from=effective_from or timezone.localdate(), created_by=user)
    audit(request, user, facility, "billing.price.set", "service_item", service.pk, code=service.code, amount=str(amount),
          payer=str(payer_id or ""), effective_from=str(row.effective_from))
    return row


@transaction.atomic
def set_package(*, facility, service_id, items, user, request=None) -> ServiceItem:
    """What the package includes: [{service_id, quantity}]. Replaces the list for later bills."""
    package = ServiceItem.objects.select_for_update().filter(pk=service_id, facility=facility).first()
    if package is None:
        raise BillingError("Choose a service of this facility.")
    chosen = {}
    for item in items:
        service = _own(ServiceItem, facility, item["service_id"], "service")
        if service.pk == package.pk or service.package_items.exists():
            raise BillingError("A package cannot contain itself or another package.")
        if service.pk in chosen:
            raise BillingError(f"{service.name} is listed twice.")
        chosen[service.pk] = item["quantity"]
    if chosen and PackageItem.objects.filter(service=package).exists():
        raise BillingError("This service is part of another package, so it cannot be a package itself.")
    package.package_items.all().delete()
    PackageItem.objects.bulk_create([
        PackageItem(tenant_id=facility.tenant_id, facility=facility, package=package, service_id=pk, quantity=quantity, created_by=user)
        for pk, quantity in chosen.items()])
    audit(request, user, facility, "billing.package.saved", "service_item", package.pk, items=len(chosen))
    return package
