import re
import unicodedata

from apps.core.text import ascii_digits

_TITLES = {"mr", "mrs", "ms", "miss", "dr", "shri", "shree", "smt", "baby", "master", "late"}


def normalize_name(name: str) -> str:
    """Basic normalisation for matching: lower case, no punctuation or
    titles, single spaces. Devanagari is kept intact: its vowel signs are
    combining marks, which a plain \\w pattern would treat as punctuation and
    use to split words apart. Spelling-variant rules for romanised Nepali
    names (v/b, sh/s ...) are added with duplicate detection, once real data
    shows which variants matter."""
    text = unicodedata.normalize("NFC", name or "").casefold()
    chars = [
        ch if (ch.isalnum() or ch.isspace() or unicodedata.category(ch).startswith("M")) else " "
        for ch in text
    ]
    words = [w for w in "".join(chars).split() if w not in _TITLES]
    return " ".join(words)


def normalize_contact(kind: str, value: str) -> str:
    """Canonical form of a phone number or e-mail, for search and duplicate
    detection. "+977 98-00000001", "009779800000001" and "९८००००००००१" all
    reduce to the same national number. Returns "" if nothing usable."""
    value = (value or "").strip()
    if kind == "email":
        return value.lower()
    digits = ascii_digits(value)
    if digits.startswith("00977"):
        digits = digits[5:]
    elif digits.startswith("977") and (value.startswith("+") or len(digits) > 10):
        # 977 is Nepal's country code; a bare 10-digit number starting 977
        # is still a valid national mobile number, so only strip with a "+"
        # or when the number is too long to be national.
        digits = digits[3:]
    if kind == "landline":
        digits = digits.lstrip("0")  # 01-4xxxxxx and 1-4xxxxxx are the same line
    return digits