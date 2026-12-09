"""Small text helpers shared by every module."""

import unicodedata


def ascii_digits(value: str) -> str:
    """Return only the digits of value as ASCII 0-9.

    Nepali forms often use Devanagari digits (०१२३). Python's int() and \\d
    accept them, so convert explicitly instead of trusting either.
    """
    return "".join(str(unicodedata.decimal(ch)) for ch in value or "" if ch.isdecimal())


def alnum_key(value: str) -> str:
    """Canonical form of an identifier for matching: letters and digits only,
    Devanagari digits converted to ASCII, upper case. So "12-34-567",
    "12 34 567" and "१२-३४-५६७" all give the same key."""
    out = []
    for ch in unicodedata.normalize("NFC", value or ""):
        if ch.isdecimal():
            out.append(str(unicodedata.decimal(ch)))
        elif ch.isalnum():
            out.append(ch.upper())
    return "".join(out)