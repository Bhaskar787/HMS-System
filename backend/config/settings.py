"""
Django settings for the Hospital Management System.
"""

from pathlib import Path
from datetime import timedelta

import environ
from corsheaders.defaults import default_headers

BASE_DIR = Path(__file__).resolve().parent.parent

env = environ.Env()
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("DJANGO_SECRET_KEY")
DEBUG = env.bool("DJANGO_DEBUG", default=False)
HMS_ENVIRONMENT = env("HMS_ENVIRONMENT", default="production")
ALLOWED_HOSTS = env.list("DJANGO_ALLOWED_HOSTS", default=[])
FIELD_ENCRYPTION_KEY = env("FIELD_ENCRYPTION_KEY")  # one Fernet key, or "new,old" while rotating
FIELD_HASH_KEY = env("FIELD_HASH_KEY")  # separate secret, used only for lookup hashes


INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",

    "rest_framework",
    "drf_spectacular",
    "django_filters",
    "corsheaders",
    "rest_framework_simplejwt.token_blacklist",

    "apps.core",
    "apps.identity",
    "apps.patients",
    "apps.scheduling",
    "apps.portal",
    "apps.queue",
    "apps.laboratory",
    "apps.microbiology",
    "apps.radiology",
    "apps.blood_bank",
    "apps.emr",
    "apps.emergency",
    "apps.ipd",
    "apps.ot",
    "apps.icu",
    "apps.stores",
    "apps.charges",
    "apps.billing",
    "apps.claims",
    "apps.finance",
    "apps.reports",
    "apps.pharmacy",
    "apps.call_centre",
    "apps.hr",
    "apps.support",
    "apps.platform_ops",
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.AuditUserMiddleware",
    "apps.core.middleware.TenantContextMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"


DATABASES = {"default": env.db("DATABASE_URL")}


AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]


LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Kathmandu"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "identity.User"

# A shared cache is required for cross-worker request throttling in production.
REDIS_URL = env("REDIS_URL", default="")
if REDIS_URL:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": REDIS_URL}}
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "NUM_PROXIES": env.int("DJANGO_TRUSTED_PROXY_COUNT", default=0),
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.identity.authentication.AuditJWTAuthentication",
    ],
    "DEFAULT_PERMISSION_CLASSES": [
        "rest_framework.permissions.IsAuthenticated",
    ],
    "EXCEPTION_HANDLER": "apps.core.exceptions.exception_handler",
    # Login limits (apps.identity.throttling). Uses Django's cache; with more
    # than one server process, point CACHES at Redis so the counts are shared.
    "DEFAULT_THROTTLE_RATES": {
        "login": "10/min",
        "login_ip": "60/min",
        "password_credential": "10/min",
        "portal_capabilities": env("PORTAL_CAPABILITIES_RATE", default="60/min"),
        "portal_patient_ip": env("PORTAL_PATIENT_IP_RATE", default="240/min"),
        "portal_patient": env("PORTAL_PATIENT_RATE", default="120/min"),
        "portal_availability": env("PORTAL_AVAILABILITY_RATE", default="60/min"),
        "portal_booking": env("PORTAL_BOOKING_RATE", default="10/min"),
        "portal_cancel": env("PORTAL_CANCEL_RATE", default="20/min"),
        "portal_payment": env("PORTAL_PAYMENT_RATE", default="20/min"),
        "portal_share_read": env("PORTAL_SHARE_READ_RATE", default="60/min"),
        "portal_auth": "20/min",       # patient register / link / login, per IP
        "analyzer_intake_ip": "240/min",
        "analyzer_intake_device": "120/min",
        "queue_board": "120/min",      # public waiting-hall board page, per IP
        "queue_ticket": "60/min",      # public ticket status page (QR on the slip), per IP
    },
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(minutes=15),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=1),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
}

from config.schema_enums import ENUMS
SPECTACULAR_SETTINGS = {
    "TITLE": "Hospital Management System API",
    "VERSION": "0.1.0",
    "ENUM_NAME_OVERRIDES": ENUMS,
}

_production_security = HMS_ENVIRONMENT == "production" and not DEBUG
CORS_ALLOWED_ORIGINS = env.list(
    "DJANGO_CORS_ALLOWED_ORIGINS",
    default=[] if _production_security else ["http://localhost:5173", "http://127.0.0.1:5173"],
)
CSRF_TRUSTED_ORIGINS = env.list("DJANGO_CSRF_TRUSTED_ORIGINS", default=[])
SECURE_SSL_REDIRECT = env.bool("DJANGO_SECURE_SSL_REDIRECT", default=_production_security)
SECURE_HSTS_SECONDS = env.int("DJANGO_SECURE_HSTS_SECONDS", default=31536000 if _production_security else 0)
SECURE_HSTS_INCLUDE_SUBDOMAINS = env.bool("DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False)
SECURE_HSTS_PRELOAD = env.bool("DJANGO_SECURE_HSTS_PRELOAD", default=False)
SESSION_COOKIE_SECURE = _production_security
CSRF_COOKIE_SECURE = _production_security
# Enable only behind a trusted proxy that strips incoming forwarded-proto headers.
if env.bool("DJANGO_TRUST_PROXY_SSL_HEADER", default=False):
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
CORS_ALLOW_HEADERS = (
    *default_headers,
    "x-tenant-slug",
    "x-facility-code",
    "x-department-code",
    "idempotency-key",
)


# Patient portal (apps.portal)
PORTAL_FACILITY_CODE = env("PORTAL_FACILITY_CODE", default="")   # where online sign-ups are registered
PORTAL_SYNTHETIC_LAB_REPORTS_ENABLED = env.bool("PORTAL_SYNTHETIC_LAB_REPORTS_ENABLED", default=False)
PORTAL_PRIVACY_NOTICE_VERSION = "2026-12"                               # version of the notice patients accept

# Payment for online bookings. "demo" = a Pay button that confirms without real money
# Anything else switches demo pay off. Real gateways
# (eSewa, Khalti) come later. Off by default when DEBUG is off, so production never
# gives free bookings by accident.
PAYMENT_MODE = env("PAYMENT_MODE", default="demo" if DEBUG else "off")
PORTAL_DEMO_CONFIRMATION_ENABLED = env.bool("PORTAL_DEMO_CONFIRMATION_ENABLED", default=False)
NO_SHOW_GRACE_MINUTES = env.int("NO_SHOW_GRACE_MINUTES", default=30)
if NO_SHOW_GRACE_MINUTES < 0:
    raise ValueError("NO_SHOW_GRACE_MINUTES must be nonnegative.")
DEMO_CONSULTATION_FEE_NPR = "500.00"

# Patient OTP delivery is disabled until an operator configures a provider and key.
PORTAL_OTP_PROVIDER = env("PORTAL_OTP_PROVIDER", default="")
PORTAL_OTP_HMAC_KEY = env("PORTAL_OTP_HMAC_KEY", default="")
PORTAL_DEV_OTP_ISOLATED = env.bool("PORTAL_DEV_OTP_ISOLATED", default=False)
PORTAL_DEV_OTP_ALLOW_HMS_DB = env.bool("PORTAL_DEV_OTP_ALLOW_HMS_DB", default=False)
PORTAL_DEV_OTP_PHONES = env.list("PORTAL_DEV_OTP_PHONES", default=[])
PORTAL_DEV_OTP_OUTBOX = env("PORTAL_DEV_OTP_OUTBOX", default="")
if PORTAL_OTP_PROVIDER == "apps.portal.local_sms.LocalDevelopmentSMSProvider":
    DEFAULT_EXCEPTION_REPORTER_FILTER = "apps.portal.reporting.LocalOTPExceptionReporterFilter"
PORTAL_OTP_TTL_SECONDS = 300
PORTAL_OTP_RESEND_SECONDS = 60
PORTAL_OTP_MAX_ATTEMPTS = 5
PORTAL_OTP_WINDOW_SECONDS = 900
PORTAL_OTP_CONTACT_SEND_LIMIT = 5
PORTAL_OTP_IP_SEND_LIMIT = 30
PORTAL_OTP_CONTACT_VERIFY_LIMIT = 15
PORTAL_OTP_IP_VERIFY_LIMIT = 100

# Booking keys remain reserved until operational cleanup.
BOOKING_KEY_RETENTION_HOURS = env.int("BOOKING_KEY_RETENTION_HOURS", default=48)
OTP_CHALLENGE_RETENTION_DAYS = env.int("OTP_CHALLENGE_RETENTION_DAYS", default=30)
APPOINTMENT_MAX_PAGE_SIZE = max(1, min(100, env.int("APPOINTMENT_MAX_PAGE_SIZE", default=100)))
APPOINTMENT_PAGE_SIZE = max(1, min(APPOINTMENT_MAX_PAGE_SIZE, env.int("APPOINTMENT_PAGE_SIZE", default=20)))

# Staff onboarding email is disabled until explicitly configured.
STAFF_EMAIL_MODE = env("STAFF_EMAIL_MODE", default="disabled")
STAFF_EMAIL_FROM = env("STAFF_EMAIL_FROM", default="")
STAFF_LOGIN_URL = env("STAFF_LOGIN_URL", default="")
STAFF_SUPPORT_CONTACT = env("STAFF_SUPPORT_CONTACT", default="Contact your hospital administrator.")
STAFF_EMAIL_OUTBOX = env("STAFF_EMAIL_OUTBOX", default="")
STAFF_INVITE_TTL_SECONDS = env.int("STAFF_INVITE_TTL_SECONDS", default=86400)
STAFF_RESET_TTL_SECONDS = env.int("STAFF_RESET_TTL_SECONDS", default=3600)
STAFF_SETUP_TTL_SECONDS = env.int("STAFF_SETUP_TTL_SECONDS", default=900)
STAFF_RESEND_COOLDOWN_SECONDS = env.int("STAFF_RESEND_COOLDOWN_SECONDS", default=60)
STAFF_INVITE_MAX_ATTEMPTS = env.int("STAFF_INVITE_MAX_ATTEMPTS", default=5)
if min(STAFF_INVITE_TTL_SECONDS, STAFF_RESET_TTL_SECONDS, STAFF_SETUP_TTL_SECONDS, STAFF_INVITE_MAX_ATTEMPTS) < 1 or STAFF_RESEND_COOLDOWN_SECONDS < 0:
    raise ValueError("Invalid staff credential policy.")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = True
EMAIL_USE_SSL = False

# Walk-in tickets (apps.queue): fee paid at the counter until Billing exists.
WALK_IN_FEE_NPR = env("WALK_IN_FEE_NPR", default="505.00")

# Catalogue routing is explicitly approved by facility and department code.
LABORATORY_PERFORMING_DEPARTMENTS = env.list("LABORATORY_PERFORMING_DEPARTMENTS", default=[])
LABORATORY_OPERATIONALLY_APPROVED_FACILITIES = env.list("LABORATORY_OPERATIONALLY_APPROVED_FACILITIES", default=[])

# Temporary standalone order policy. All independent isolation checks must also pass.
LABORATORY_SYNTHETIC_ORDERING_ENABLED = env.bool("LABORATORY_SYNTHETIC_ORDERING_ENABLED", default=False)
LABORATORY_ORDER_INTEGRATION_MODE = env("LABORATORY_ORDER_INTEGRATION_MODE", default="")

# An explicitly provisioned private directory is required for synthetic report artifacts.
ANALYZER_SYNTHETIC_INTAKE_ENABLED = env.bool("ANALYZER_SYNTHETIC_INTAKE_ENABLED", default=False)
LABORATORY_REPORT_STORAGE_ROOT = env("LABORATORY_REPORT_STORAGE_ROOT", default="")
