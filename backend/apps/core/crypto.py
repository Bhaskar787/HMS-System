"""Field-level encryption and keyed hashing for sensitive identifiers
(national ID, citizenship number). Key comes from FIELD_ENCRYPTION_KEY."""

import hashlib
import hmac

from cryptography.fernet import Fernet
from django.conf import settings


def _fernet() -> Fernet:
    return Fernet(settings.FIELD_ENCRYPTION_KEY.encode())


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def lookup_hash(value: str) -> str:
    """Keyed hash used to search and detect duplicates without decrypting."""
    normalised = "".join(value.split()).upper()
    return hmac.new(settings.FIELD_ENCRYPTION_KEY.encode(), normalised.encode(), hashlib.sha256).hexdigest()
