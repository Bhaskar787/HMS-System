"""Field-level encryption and keyed hashing for sensitive identifiers
(national ID, citizenship number).

Two separate secrets, both from the environment:
  FIELD_ENCRYPTION_KEY  Fernet key(s) used to encrypt. To rotate, put the new
                        key first and keep the old one after a comma:
                        "new_key,old_key". New data uses the first key; old
                        data still decrypts.
  FIELD_HASH_KEY        secret used only for the lookup hash. Kept separate so
                        that neither key can be derived from, or rotated with,
                        the other.
"""

import hashlib
import hmac
from functools import lru_cache

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings

from .text import alnum_key


def encryption_keys() -> list[str]:
    return [k.strip() for k in settings.FIELD_ENCRYPTION_KEY.split(",") if k.strip()]


@lru_cache(maxsize=8)
def _build(key_string: str) -> MultiFernet:
    keys = [k.strip() for k in key_string.split(",") if k.strip()]
    return MultiFernet([Fernet(k.encode()) for k in keys])


def _fernet() -> MultiFernet:
    return _build(settings.FIELD_ENCRYPTION_KEY)


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def normalize_identifier(value: str) -> str:
    return alnum_key(value)


def lookup_hash(value: str) -> str:
    """Keyed hash used to search and detect duplicates without decrypting.
    Punctuation, spaces, case and Devanagari digits are ignored."""
    return hmac.new(
        settings.FIELD_HASH_KEY.encode(),
        normalize_identifier(value).encode(),
        hashlib.sha256,
    ).hexdigest()