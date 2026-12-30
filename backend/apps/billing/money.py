"""The only place where money is rounded: to the paisa, half up, once per line. Totals are
sums of rounded lines, so an invoice always adds up."""
from decimal import ROUND_HALF_UP, Decimal

PAISA = Decimal("0.01")
ZERO = Decimal("0.00")
HUNDRED = Decimal("100")


def rounded(amount) -> Decimal:
    return Decimal(amount).quantize(PAISA, rounding=ROUND_HALF_UP)


def share(total: Decimal, weights: list[Decimal]) -> list[Decimal]:
    """Split a discount over lines in proportion. The running total is rounded, not each part,
    so the parts always add up to the discount and none exceeds its line."""
    whole, running, given, parts = sum(weights, ZERO), ZERO, ZERO, []
    for weight in weights:
        running += weight
        upto = rounded(total * running / whole) if whole else ZERO
        parts.append(upto - given)
        given = upto
    return parts


def tax_split(amount: Decimal, rate: Decimal, inclusive: bool) -> tuple[Decimal, Decimal]:
    """(amount before tax, tax) for one line after discount."""
    if inclusive:
        tax = rounded(amount * rate / (HUNDRED + rate))
        return amount - tax, tax
    return amount, rounded(amount * rate / HUNDRED)


def portion(amount: Decimal, part: Decimal, whole: Decimal) -> Decimal:
    """What `part` of `whole` units is worth. Used on running totals, so that returning a line
    piece by piece gives back exactly what was charged."""
    return amount if part == whole else rounded(amount * part / whole)
