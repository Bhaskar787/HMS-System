"""UHID format: <PREFIX>-<7 digit number>-<check digit>, e.g. A01-0012345-6.

The check digit is a Verhoeff digit computed over the 7-digit number. It
catches every single-digit typo and every swap of two adjacent digits.
"""

import re

from django.core.exceptions import ValidationError

_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6],
    [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8],
    [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2],
    [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4],
    [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9],
    [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2],
    [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0],
    [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5],
    [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]
_INV = [0, 4, 3, 2, 1, 5, 6, 7, 8, 9]

NUMBER_DIGITS = 7
# ASCII only: \d and $ would also accept Devanagari digits and a trailing newline.
_PREFIX_RE = re.compile(r"[A-Z][0-9]{2}", re.ASCII)
_UHID_RE = re.compile(r"([A-Z][0-9]{2})-([0-9]{7})-([0-9])", re.ASCII)


def _require_ascii_digits(number: str) -> None:
    if not (number and number.isascii() and number.isdigit()):
        raise ValueError("Only ASCII digits 0-9 are allowed.")


def verhoeff_check_digit(number: str) -> int:
    _require_ascii_digits(number)
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return _INV[c]


def verhoeff_is_valid(number_with_check: str) -> bool:
    _require_ascii_digits(number_with_check)
    c = 0
    for i, ch in enumerate(reversed(number_with_check)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def format_uhid(prefix: str, number: int) -> str:
    if not _PREFIX_RE.fullmatch(prefix or ""):
        raise ValueError(f"UHID prefix must be one capital letter and two digits, got {prefix!r}")
    if number < 1:
        raise ValueError("UHID number must be 1 or more")
    digits = f"{number:0{NUMBER_DIGITS}d}"
    if len(digits) > NUMBER_DIGITS:
        raise ValueError("UHID number space exhausted for this prefix")
    return f"{prefix}-{digits}-{verhoeff_check_digit(digits)}"


def is_valid_uhid(value: str) -> bool:
    if not isinstance(value, str):
        return False
    match = _UHID_RE.fullmatch(value)
    if not match:
        return False
    _, digits, check = match.groups()
    return verhoeff_is_valid(digits + check)


def validate_uhid(value: str) -> None:
    """Django field validator."""
    if not is_valid_uhid(value):
        raise ValidationError("Not a valid UHID (wrong format or check digit).", code="invalid_uhid")