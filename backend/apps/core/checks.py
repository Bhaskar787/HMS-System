"""Start-up checks: a bad or missing key should stop the server at boot, not
fail on the first patient who has a citizenship number."""

from django.conf import settings
from django.core.checks import Error, Tags, register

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


@register(Tags.security, deploy=True)
def check_production_transport(app_configs=None, **kwargs):
    """Reject unsafe production settings during deployment checks."""
    if settings.HMS_ENVIRONMENT != "production":
        return []
    errors = []
    if settings.DEBUG:
        errors.append(Error("DEBUG must be disabled in production.", id="core.E010"))
    if not settings.ALLOWED_HOSTS or "*" in settings.ALLOWED_HOSTS:
        errors.append(Error("Configure explicit production allowed hosts.", id="core.E011"))
    if not settings.SECURE_SSL_REDIRECT or settings.SECURE_HSTS_SECONDS <= 0:
        errors.append(Error("Production requires HTTPS redirects and HSTS.", id="core.E012"))
    if not settings.SESSION_COOKIE_SECURE or not settings.CSRF_COOKIE_SECURE:
        errors.append(Error("Production cookies must be secure.", id="core.E013"))
    origins = [*settings.CORS_ALLOWED_ORIGINS, *settings.CSRF_TRUSTED_ORIGINS]
    if any(not origin.startswith("https://") for origin in origins):
        errors.append(Error("Production browser origins must use HTTPS.", id="core.E014"))
    return errors
