"""UHID format: <PREFIX>-<7 digit number>-<check digit>, e.g. A01-0012345-6.

The check digit is a Verhoeff digit computed over the 7-digit number. It
catches every single-digit typo and every swap of two adjacent digits.
"""

import re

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
_UHID_RE = re.compile(r"^([A-Z]\d{2})-(\d{7})-(\d)$")


def verhoeff_check_digit(number: str) -> int:
    c = 0
    for i, ch in enumerate(reversed(number)):
        c = _D[c][_P[(i + 1) % 8][int(ch)]]
    return _INV[c]


def verhoeff_is_valid(number_with_check: str) -> bool:
    c = 0
    for i, ch in enumerate(reversed(number_with_check)):
        c = _D[c][_P[i % 8][int(ch)]]
    return c == 0


def format_uhid(prefix: str, number: int) -> str:
    digits = f"{number:0{NUMBER_DIGITS}d}"
    if len(digits) > NUMBER_DIGITS:
        raise ValueError("UHID number space exhausted for this prefix")
    return f"{prefix}-{digits}-{verhoeff_check_digit(digits)}"


def is_valid_uhid(value: str) -> bool:
    match = _UHID_RE.match(value or "")
    if not match:
        return False
    _, digits, check = match.groups()
    return verhoeff_is_valid(digits + check)
