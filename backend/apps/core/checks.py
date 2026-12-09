"""Start-up checks: a bad or missing key should stop the server at boot, not
fail on the first patient who has a citizenship number."""

from django.conf import settings
from django.core.checks import Error, register

from . import crypto


@register()
def check_field_keys(app_configs=None, **kwargs):
    errors = []

    keys = crypto.encryption_keys()
    if not keys:
        errors.append(Error("FIELD_ENCRYPTION_KEY is empty.", id="core.E001"))
    else:
        try:
            crypto._build(settings.FIELD_ENCRYPTION_KEY)
        except (ValueError, TypeError):
            errors.append(
                Error(
                    "FIELD_ENCRYPTION_KEY is not a valid Fernet key.",
                    hint="Generate one with: python -c 'from cryptography.fernet import Fernet; "
                    "print(Fernet.generate_key().decode())'",
                    id="core.E001",
                )
            )

    hash_key = getattr(settings, "FIELD_HASH_KEY", "")
    if len(hash_key) < 32:
        errors.append(
            Error(
                "FIELD_HASH_KEY must be at least 32 characters.",
                hint="Generate one with: python -c 'import secrets; print(secrets.token_urlsafe(48))'",
                id="core.E002",
            )
        )
    elif hash_key in keys:
        errors.append(
            Error("FIELD_HASH_KEY must differ from FIELD_ENCRYPTION_KEY.", id="core.E003")
        )
    return errors