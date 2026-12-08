import re

_TITLES = {"mr", "mrs", "ms", "miss", "dr", "shri", "shree", "smt", "baby", "master", "late"}


def normalize_name(name: str) -> str:
    """Basic normalisation for matching: lower case, no punctuation or
    titles, single spaces. Spelling-variant rules for romanised Nepali names
    (v/b, sh/s ...) are added with duplicate detection, once real data
    shows which variants matter."""
    text = re.sub(r"[^\w\s]", " ", name.casefold())
    words = [w for w in text.split() if w not in _TITLES]
    return " ".join(words)
