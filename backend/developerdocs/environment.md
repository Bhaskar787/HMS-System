# Environment configuration reference

Read settings from backend/config/settings.py and the safe placeholders in
backend/.env.example. Environment variables take precedence over the local
backend/.env file. Keep real values in a protected environment or secret manager.
Do not print full database URLs or keys.

## Required server settings

| Variable | Purpose |
|---|---|
| DJANGO_SECRET_KEY | Secret Django signing key, unique per environment |
| DATABASE_URL | Secret PostgreSQL URL, locally targeting 127.0.0.1:5433/hms_db |
| FIELD_ENCRYPTION_KEY | Secret Fernet key or rotation list for encrypted fields |
| FIELD_HASH_KEY | Separate secret for lookup hashing |
| HMS_ENVIRONMENT | Defaults to production, set development explicitly for local work |
| DJANGO_DEBUG | Defaults to false, enable only locally |
| DJANGO_ALLOWED_HOSTS | Comma-separated allowed hosts, use exact values |

Generate a Fernet key in a private terminal with
`python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.
Generate independent random secrets using Python secrets.token_urlsafe(48).
Do not reuse production keys for local development or rotate encryption keys
without a migration and recovery plan.

## Optional deployment and session settings

| Variable | Default and purpose |
|---|---|
| DJANGO_CORS_ALLOWED_ORIGINS | Local Vite origins outside production, otherwise empty |
| DJANGO_CSRF_TRUSTED_ORIGINS | Empty, exact trusted origins |
| DJANGO_TRUSTED_PROXY_COUNT | 0, configure only for a verified proxy topology |
| DJANGO_TRUST_PROXY_SSL_HEADER | False, only behind a proxy that strips untrusted headers |
| DJANGO_SECURE_SSL_REDIRECT | Production security default true |
| DJANGO_SECURE_HSTS_SECONDS | Production security default 31536000 |
| DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS | False, review domain scope first |
| DJANGO_SECURE_HSTS_PRELOAD | False, review preload implications first |
| REDIS_URL | Optional shared throttle cache, required for reliable multi-worker deployment |

JWT lifetimes are currently configured in settings.py, with 15-minute access
and one-day rotating refresh tokens. Refresh rotation and blacklisting are
enabled. Session versions revoke previously issued sessions.

## Portal and scheduling

| Variable | Default and purpose |
|---|---|
| PORTAL_FACILITY_CODE | Empty, single active facility for portal operations |
| PORTAL_OTP_PROVIDER | Empty, trusted SMS provider class path |
| PORTAL_OTP_HMAC_KEY | Secret random key of at least 32 characters |
| PORTAL_CAPABILITIES_RATE | 60/min |
| PORTAL_PATIENT_RATE | 120/min |
| PORTAL_PATIENT_IP_RATE | 240/min |
| PORTAL_AVAILABILITY_RATE | 60/min |
| PORTAL_BOOKING_RATE | 10/min |
| PORTAL_CANCEL_RATE | 20/min |
| PAYMENT_MODE | Demo by default only with DEBUG, otherwise off |
| PORTAL_DEMO_CONFIRMATION_ENABLED | False, additional explicit demo gate |
| NO_SHOW_GRACE_MINUTES | 30, after captured session end |
| BOOKING_KEY_RETENTION_HOURS | 48 |
| OTP_CHALLENGE_RETENTION_DAYS | 30 |
| APPOINTMENT_PAGE_SIZE | 20 |
| APPOINTMENT_MAX_PAGE_SIZE | 100, capped at 100 |

OTP challenge lifetime is 300 seconds, resend cooldown 60 seconds and maximum
attempts five. Database counters enforce contact and IP limits. These values
are constants in settings.py. DRF cache throttles are approximate.

## Development-only OTP settings

| Variable | Default and purpose |
|---|---|
| PORTAL_DEV_OTP_ISOLATED | False, opt in for hms_otp_dev_ database names |
| PORTAL_DEV_OTP_ALLOW_HMS_DB | False, opt in for local hms_db on port 5433 |
| PORTAL_DEV_OTP_PHONES | Empty, explicit synthetic number allowlist |
| PORTAL_DEV_OTP_OUTBOX | Empty, private absolute directory outside the repository |

The local provider additionally requires development mode, DEBUG, loopback
requests and a private owner-only directory. Keep its key stable across
restarts. See [local OTP](local-otp-development.md). Never enable it in production.

## Staff email and secrets

| Variable | Default and purpose |
|---|---|
| STAFF_EMAIL_MODE | disabled, or local or smtp |
| STAFF_EMAIL_FROM | Verified sender address |
| STAFF_LOGIN_URL | Trusted HTTPS URL ending in /login, loopback HTTP only in development |
| STAFF_SUPPORT_CONTACT | Hospital administrator contact text |
| STAFF_EMAIL_OUTBOX | Private absolute directory for local encrypted mail |
| EMAIL_HOST | SMTP hostname |
| EMAIL_PORT | 587 |
| EMAIL_HOST_USER | Secret SMTP username |
| EMAIL_HOST_PASSWORD | Secret SMTP password or provider app password |
| STAFF_INVITE_TTL_SECONDS | 86400 |
| STAFF_RESET_TTL_SECONDS | 3600 |
| STAFF_SETUP_TTL_SECONDS | 900 |
| STAFF_RESEND_COOLDOWN_SECONDS | 60 |
| STAFF_INVITE_MAX_ATTEMPTS | 5 |

TLS is enabled and SSL mode is disabled in the SMTP implementation. Use
placeholders such as <SMTP_USER> in templates and never include actual credentials.
HMS_DEMO_PASSWORD is an optional local seed command input. Do not set it in
production. VITE_API_URL is a public frontend build setting and must never hold
secrets.

## C4A5A synthetic report storage

Set `LABORATORY_REPORT_STORAGE_ROOT` to a canonical absolute directory outside the source tree and all served media and static directories. Provision it under the backend service account with mode 0700. The unset default makes generation and artifact download unavailable. The existing synthetic LIS gate requires disposable loopback PostgreSQL. See the [storage and audit contract](phase-c4a5a-laboratory-report-foundation.md#private-storage-and-audit).
