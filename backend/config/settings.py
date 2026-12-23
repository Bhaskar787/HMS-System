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
]

MIDDLEWARE = [
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.core.middleware.AuditUserMiddleware",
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

REST_FRAMEWORK = {
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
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
        "portal_auth": "20/min",       # patient register / link / login, per IP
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

SPECTACULAR_SETTINGS = {
    "TITLE": "Hospital Management System API",
    "VERSION": "0.1.0",
}

CORS_ALLOWED_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
CORS_ALLOW_HEADERS = (
    *default_headers,
    "x-facility-code",
    "x-department-code",
)


# Patient portal (apps.portal)
PORTAL_FACILITY_CODE = env("PORTAL_FACILITY_CODE", default="A01")   # where online sign-ups are registered
PORTAL_PRIVACY_NOTICE_VERSION = "2026-12"                               # version of the notice patients accept

# Payment for online bookings. "demo" = a Pay button that confirms without real money
# Anything else switches demo pay off. Real gateways
# (eSewa, Khalti) come later. Off by default when DEBUG is off, so production never
# gives free bookings by accident.
PAYMENT_MODE = env("PAYMENT_MODE", default="demo" if DEBUG else "off")
DEMO_CONSULTATION_FEE_NPR = "500.00"   

# Walk-in tickets (apps.queue): fee paid at the counter until Billing exists.
WALK_IN_FEE_NPR = env("WALK_IN_FEE_NPR", default="505.00")