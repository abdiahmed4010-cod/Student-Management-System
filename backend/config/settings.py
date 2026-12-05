"""
Django settings for the STUDENTLY backend foundation (Phase 3.1).

Architecture Reference:
- Approved Phase 2 documentation under `documentation/phase-2/`
- Single-module, environment-driven configuration with explicit distinction
  between `development` and `production` modes.
- No business applications, custom user model, JWT authentication, RBAC, or
  production MySQL configuration are enabled in Stage 3.1.
"""

import os
from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.db.backends.signals import connection_created
from dotenv import load_dotenv

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Load local environment variables from backend/.env if present.
# Existing process environment variables take precedence over .env values.
load_dotenv(BASE_DIR / ".env", override=False)


def _get_bool_env(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _get_list_env(name: str, default: list[str] | None = None) -> list[str]:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return list(default) if default is not None else []
    return [item.strip() for item in raw.split(",") if item.strip()]


# ------------------------------------------------------------------------------
# Environment & Core Security Settings
# ------------------------------------------------------------------------------

DJANGO_ENV = os.getenv("DJANGO_ENV", "development").strip().lower()
if DJANGO_ENV not in {"development", "production"}:
    raise ImproperlyConfigured(
        "DJANGO_ENV must be either 'development' or 'production'."
    )

IS_PRODUCTION = DJANGO_ENV == "production"

DEBUG = _get_bool_env("DJANGO_DEBUG", default=not IS_PRODUCTION)
if IS_PRODUCTION and DEBUG:
    raise ImproperlyConfigured(
        "DJANGO_DEBUG cannot be enabled when DJANGO_ENV='production'."
    )

SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "").strip()
INSECURE_SECRET_PLACEHOLDERS = {
    "YOUR_EXISTING_SECRET_KEY",
    "replace-with-your-secret-key",
    "change-me",
    "secret",
}
if not SECRET_KEY:
    raise ImproperlyConfigured(
        "DJANGO_SECRET_KEY environment variable must be set."
    )
if IS_PRODUCTION and (
    SECRET_KEY in INSECURE_SECRET_PLACEHOLDERS
    or SECRET_KEY.startswith("replace-with-")
    or SECRET_KEY.startswith("django-insecure-")
    or len(SECRET_KEY) < 50
):
    raise ImproperlyConfigured(
        "A strong, non-placeholder DJANGO_SECRET_KEY (at least 50 characters) "
        "is required when DJANGO_ENV='production'."
    )

ALLOWED_HOSTS = _get_list_env(
    "DJANGO_ALLOWED_HOSTS",
    default=["127.0.0.1", "localhost"] if DEBUG else [],
)
if IS_PRODUCTION and (not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS):
    raise ImproperlyConfigured(
        "DJANGO_ALLOWED_HOSTS must be explicitly configured without wildcards "
        "when DJANGO_ENV='production'."
    )


# ------------------------------------------------------------------------------
# Application Definition (Stage 3.1 Foundation Only — No Business Apps)
# ------------------------------------------------------------------------------

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "rest_framework_simplejwt",
    "rest_framework_simplejwt.token_blacklist",
    "apps.core",
    "apps.accounts",
    "apps.academics",
    "apps.students",
    "apps.attendance",
    "apps.examinations",
    "apps.finances",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "config.middleware.ExplicitCORSMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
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
ASGI_APPLICATION = "config.asgi.application"


# ------------------------------------------------------------------------------
# Database (SQLite by default; explicitly selected MySQL for staging/production)
# ------------------------------------------------------------------------------

DB_ENGINE = os.getenv("DB_ENGINE", "sqlite").strip().lower()
if DB_ENGINE not in {"sqlite", "mysql"}:
    raise ImproperlyConfigured(
        "Unsupported DB_ENGINE. Choose either 'sqlite' or 'mysql'."
    )

if DB_ENGINE == "sqlite":
    SQLITE_DB_NAME = os.getenv("SQLITE_DB_NAME", "db.sqlite3").strip() or "db.sqlite3"
    if SQLITE_DB_NAME == ":memory:":
        SQLITE_DB_PATH = ":memory:"
    else:
        _raw_db_path = Path(SQLITE_DB_NAME)
        SQLITE_DB_PATH = (
            _raw_db_path.resolve()
            if _raw_db_path.is_absolute()
            else (BASE_DIR / _raw_db_path).resolve()
        )
        SQLITE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)

    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.sqlite3",
            "NAME": SQLITE_DB_PATH,
        }
    }
else:
    _mysql_required = ("DB_NAME", "DB_USER", "DB_PASSWORD", "DB_HOST", "DB_PORT")
    _mysql_values = {name: os.getenv(name, "").strip() for name in _mysql_required}
    _mysql_missing = [name for name, value in _mysql_values.items() if not value]
    if _mysql_missing:
        raise ImproperlyConfigured(
            "DB_ENGINE='mysql' requires non-empty values for: "
            + ", ".join(_mysql_missing)
            + "."
        )

    try:
        _mysql_port = int(_mysql_values["DB_PORT"])
    except ValueError as exc:
        raise ImproperlyConfigured("DB_PORT must be an integer from 1 to 65535.") from exc
    if not 1 <= _mysql_port <= 65535:
        raise ImproperlyConfigured("DB_PORT must be an integer from 1 to 65535.")

    DB_CONN_MAX_AGE = os.getenv("DB_CONN_MAX_AGE", "60").strip()
    try:
        DB_CONN_MAX_AGE = int(DB_CONN_MAX_AGE)
    except ValueError as exc:
        raise ImproperlyConfigured("DB_CONN_MAX_AGE must be a non-negative integer.") from exc
    if DB_CONN_MAX_AGE < 0:
        raise ImproperlyConfigured("DB_CONN_MAX_AGE must be a non-negative integer.")

    DB_CHARSET = os.getenv("DB_CHARSET", "utf8mb4").strip().lower()
    if DB_CHARSET != "utf8mb4":
        raise ImproperlyConfigured("DB_CHARSET must be 'utf8mb4'.")

    DB_COLLATION = os.getenv("DB_COLLATION", "utf8mb4_unicode_ci").strip().lower()
    if DB_COLLATION not in {"utf8mb4_unicode_ci", "utf8mb4_0900_ai_ci"}:
        raise ImproperlyConfigured(
            "DB_COLLATION must be 'utf8mb4_unicode_ci' or 'utf8mb4_0900_ai_ci'."
        )

    DB_ISOLATION_LEVEL = os.getenv("DB_ISOLATION_LEVEL", "read committed").strip().lower()
    if DB_ISOLATION_LEVEL not in {
        "read uncommitted",
        "read committed",
        "repeatable read",
        "serializable",
    }:
        raise ImproperlyConfigured(
            "DB_ISOLATION_LEVEL must be one of: read uncommitted, read committed, "
            "repeatable read, serializable."
        )

    # Values that enter this SQL are validated against fixed allowlists above.
    # Keep strict mode enabled and make new Django-created tables use InnoDB.
    _mysql_init_command = (
        "SET SESSION sql_mode='STRICT_TRANS_TABLES,ERROR_FOR_DIVISION_BY_ZERO,"
        "NO_ENGINE_SUBSTITUTION', SESSION default_storage_engine='InnoDB', "
        "SESSION character_set_connection='utf8mb4', "
        f"SESSION collation_connection='{DB_COLLATION}'"
    )
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.mysql",
            "NAME": _mysql_values["DB_NAME"],
            "USER": _mysql_values["DB_USER"],
            "PASSWORD": _mysql_values["DB_PASSWORD"],
            "HOST": _mysql_values["DB_HOST"],
            "PORT": str(_mysql_port),
            "CONN_MAX_AGE": DB_CONN_MAX_AGE,
            "OPTIONS": {
                "charset": DB_CHARSET,
                "init_command": _mysql_init_command,
                "isolation_level": DB_ISOLATION_LEVEL,
            },
        }
    }


def _enable_sqlite_foreign_keys(sender, connection, **kwargs):
    """Enforce SQLite foreign key constraints on every connection (Phase 2)."""
    if connection.vendor == "sqlite":
        with connection.cursor() as cursor:
            cursor.execute("PRAGMA foreign_keys = ON;")


connection_created.connect(
    _enable_sqlite_foreign_keys,
    dispatch_uid="studently_enable_sqlite_foreign_keys",
)


# ------------------------------------------------------------------------------
# Password Validation
# ------------------------------------------------------------------------------

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
    {
        "NAME": "apps.accounts.validators.DisallowDemoPasswordsValidator",
    },
]


# ------------------------------------------------------------------------------
# Internationalization & Time Zone
# ------------------------------------------------------------------------------

LANGUAGE_CODE = os.getenv("DJANGO_LANGUAGE_CODE", "en-us").strip() or "en-us"
TIME_ZONE = os.getenv("DJANGO_TIME_ZONE", "UTC").strip() or "UTC"
USE_I18N = True
USE_TZ = True


# ------------------------------------------------------------------------------
# Static Files, Media Storage & Upload Limits (Phase 2 / DEP-11)
# ------------------------------------------------------------------------------

STATIC_URL = "static/"
STATIC_ROOT = (BASE_DIR / "staticfiles").resolve()

_PROJECT_ROOT = BASE_DIR.parent.resolve()
_FORBIDDEN_STORAGE_ROOTS = (
    (BASE_DIR / "apps").resolve(),
    (BASE_DIR / "config").resolve(),
    STATIC_ROOT,
    (_PROJECT_ROOT / "assets").resolve(),
    (_PROJECT_ROOT / "dist").resolve(),
    (_PROJECT_ROOT / "public").resolve(),
)


def _is_within_or_equal(candidate: Path, parent: Path) -> bool:
    try:
        candidate.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _resolve_isolated_dir(env_name: str, default_path: Path) -> Path:
    raw = os.getenv(env_name, "").strip()
    target = Path(raw).resolve() if raw else default_path.resolve()
    for forbidden in _FORBIDDEN_STORAGE_ROOTS:
        if _is_within_or_equal(target, forbidden) or _is_within_or_equal(forbidden, target):
            raise ImproperlyConfigured(
                f"{env_name} ('{target}') cannot overlap application source, static, or public asset directories."
            )
    return target


MEDIA_URL = "/media/"
MEDIA_ROOT = _resolve_isolated_dir("DJANGO_MEDIA_ROOT", BASE_DIR / "media")
PRIVATE_MEDIA_ROOT = _resolve_isolated_dir("DJANGO_PRIVATE_MEDIA_ROOT", BASE_DIR / "private_media")
if _is_within_or_equal(PRIVATE_MEDIA_ROOT, MEDIA_ROOT) or _is_within_or_equal(MEDIA_ROOT, PRIVATE_MEDIA_ROOT):
    raise ImproperlyConfigured(
        "DJANGO_PRIVATE_MEDIA_ROOT and DJANGO_MEDIA_ROOT must be separate directories."
    )

MEDIA_MAX_UPLOAD_BYTES = int(os.getenv("MEDIA_MAX_UPLOAD_BYTES", str(5 * 1024 * 1024)))
if MEDIA_MAX_UPLOAD_BYTES <= 0 or MEDIA_MAX_UPLOAD_BYTES > 50 * 1024 * 1024:
    raise ImproperlyConfigured("MEDIA_MAX_UPLOAD_BYTES must be between 1 byte and 50 MB.")

FILE_UPLOAD_MAX_MEMORY_SIZE = min(2 * 1024 * 1024, MEDIA_MAX_UPLOAD_BYTES)
DATA_UPLOAD_MAX_MEMORY_SIZE = max(MEDIA_MAX_UPLOAD_BYTES + 512 * 1024, 5 * 1024 * 1024)
FILE_UPLOAD_PERMISSIONS = 0o640
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o750


# ------------------------------------------------------------------------------
# Configurable Django Admin URL (Phase 2 / DEP-11)
# Note: URL path configuration is defense-in-depth only; authentication, active
# ADMIN staff verification, and model-level RBAC remain the primary controls.
# ------------------------------------------------------------------------------

_raw_admin_url = os.getenv("DJANGO_ADMIN_URL", "admin/").strip().lstrip("/")
if not _raw_admin_url or "*" in _raw_admin_url or ".." in _raw_admin_url:
    raise ImproperlyConfigured("DJANGO_ADMIN_URL must be a valid relative path without wildcards or traversal.")
if not _raw_admin_url.endswith("/"):
    _raw_admin_url = f"{_raw_admin_url}/"
if _raw_admin_url.startswith(("api/", "health/", "media/", "static/")):
    raise ImproperlyConfigured("DJANGO_ADMIN_URL cannot collide with API, health, static, or media routes.")
DJANGO_ADMIN_URL = _raw_admin_url


# ------------------------------------------------------------------------------
# Default Primary Key Field Type
# ------------------------------------------------------------------------------

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"


# ------------------------------------------------------------------------------
# Custom User Model & Authentication (Stage 3.3)
# ------------------------------------------------------------------------------

AUTH_USER_MODEL = "accounts.User"


# ------------------------------------------------------------------------------
# Django REST Framework & SimpleJWT Configuration (Stage 3.3 / Phase 2 DEP-07)
# ------------------------------------------------------------------------------

_DEFAULT_RENDERER_CLASSES = (
    ("rest_framework.renderers.JSONRenderer",)
    if (IS_PRODUCTION or not DEBUG)
    else (
        "rest_framework.renderers.JSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    )
)

API_DEFAULT_PAGE_SIZE = int(os.getenv("API_DEFAULT_PAGE_SIZE", "100"))
API_MAX_PAGE_SIZE = int(os.getenv("API_MAX_PAGE_SIZE", "500"))
API_MAX_BULK_BATCH_SIZE = max(1, int(os.getenv("API_MAX_BULK_BATCH_SIZE", "500")))

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "rest_framework_simplejwt.authentication.JWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "apps.accounts.permissions.IsAuthenticatedActiveUser",
    ),
    "DEFAULT_RENDERER_CLASSES": _DEFAULT_RENDERER_CLASSES,
    "DEFAULT_PAGINATION_CLASS": "config.pagination.StudentlyPageNumberPagination",
    "PAGE_SIZE": API_DEFAULT_PAGE_SIZE,
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": os.getenv("THROTTLE_ANON", "60/min"),
        "user": os.getenv("THROTTLE_USER", "600/min"),
        "auth_token": os.getenv("THROTTLE_AUTH_TOKEN", "5/min"),
        "auth_token_refresh": os.getenv("THROTTLE_AUTH_TOKEN_REFRESH", "30/min"),
        "auth_token_verify": os.getenv("THROTTLE_AUTH_TOKEN_VERIFY", "60/min"),
        "auth_change_password": os.getenv("THROTTLE_AUTH_CHANGE_PASSWORD", "5/min"),
        "auth_password_reset": os.getenv("THROTTLE_AUTH_PASSWORD_RESET", "5/hour"),
        "auth_password_reset_email": os.getenv("THROTTLE_AUTH_PASSWORD_RESET_EMAIL", "3/hour"),
        "auth_password_reset_confirm": os.getenv("THROTTLE_AUTH_PASSWORD_RESET_CONFIRM", "5/min"),
    },
    "EXCEPTION_HANDLER": "config.api_security.sanitized_exception_handler",
}

SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(
        minutes=int(os.getenv("JWT_ACCESS_TOKEN_LIFETIME_MINUTES", "30"))
    ),
    "REFRESH_TOKEN_LIFETIME": timedelta(
        days=int(os.getenv("JWT_REFRESH_TOKEN_LIFETIME_DAYS", "7"))
    ),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": os.getenv("JWT_ALGORITHM", "HS256"),
    "SIGNING_KEY": os.getenv("JWT_SIGNING_KEY", SECRET_KEY),
    "AUTH_HEADER_TYPES": ("Bearer",),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
}

# HttpOnly Refresh Cookie Configuration (Phase 2 / DEP-10)
JWT_REFRESH_COOKIE_NAME = (
    os.getenv("JWT_REFRESH_COOKIE_NAME", "alimaama_refresh_token").strip()
    or "alimaama_refresh_token"
)
JWT_REFRESH_COOKIE_PATH = "/api/v1/auth/"
JWT_REFRESH_COOKIE_HTTPONLY = True
JWT_REFRESH_COOKIE_SECURE = _get_bool_env("JWT_REFRESH_COOKIE_SECURE", default=not DEBUG)
JWT_REFRESH_COOKIE_SAMESITE = (
    os.getenv("JWT_REFRESH_COOKIE_SAMESITE", "Lax").strip() or "Lax"
)
if JWT_REFRESH_COOKIE_SAMESITE not in {"Lax", "Strict", "None"}:
    raise ImproperlyConfigured(
        "JWT_REFRESH_COOKIE_SAMESITE must be 'Lax', 'Strict', or 'None'."
    )
if JWT_REFRESH_COOKIE_SAMESITE == "None" and not JWT_REFRESH_COOKIE_SECURE:
    raise ImproperlyConfigured(
        "JWT_REFRESH_COOKIE_SAMESITE='None' requires JWT_REFRESH_COOKIE_SECURE=True."
    )


# ------------------------------------------------------------------------------
# CORS & CSRF Security Configuration (Phase 2 / DEP-07)
# ------------------------------------------------------------------------------

_LOCAL_DEV_ORIGINS = [
    "http://localhost:3000",
    "http://127.0.0.1:3000",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
]

CORS_ALLOWED_ORIGINS = [
    origin.rstrip("/")
    for origin in _get_list_env(
        "CORS_ALLOWED_ORIGINS",
        default=_LOCAL_DEV_ORIGINS if DEBUG else [],
    )
]
if any(origin == "*" or "*" in origin for origin in CORS_ALLOWED_ORIGINS):
    raise ImproperlyConfigured(
        "CORS_ALLOWED_ORIGINS cannot contain wildcard origins ('*')."
    )
CORS_ALLOW_CREDENTIALS = _get_bool_env("CORS_ALLOW_CREDENTIALS", default=False)
CORS_ALLOWED_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
CORS_ALLOWED_HEADERS = (
    "Authorization",
    "Content-Type",
    "Accept",
    "Idempotency-Key",
    "X-CSRFToken",
    "X-Requested-With",
    "X-Auth-Transport",
)
CORS_PREFLIGHT_MAX_AGE = 600

CSRF_TRUSTED_ORIGINS = [
    origin.rstrip("/")
    for origin in _get_list_env(
        "DJANGO_CSRF_TRUSTED_ORIGINS",
        default=_LOCAL_DEV_ORIGINS if DEBUG else [],
    )
]
if any(origin == "*" or "*" in origin for origin in CSRF_TRUSTED_ORIGINS):
    raise ImproperlyConfigured(
        "DJANGO_CSRF_TRUSTED_ORIGINS cannot contain wildcard origins ('*')."
    )


# ------------------------------------------------------------------------------
# Security Hardening Headers, Reverse Proxy & Production Transport Controls
# ------------------------------------------------------------------------------

# Reverse-proxy HTTPS detection: opt-in only when deployed behind a trusted
# TLS-terminating proxy that overwrites client-supplied X-Forwarded-Proto.
USE_X_FORWARDED_PROTO = _get_bool_env("DJANGO_USE_X_FORWARDED_PROTO", default=False)
if USE_X_FORWARDED_PROTO:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
else:
    SECURE_PROXY_SSL_HEADER = None

X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True
CSRF_COOKIE_SAMESITE = "Lax"

if not DEBUG:
    SECURE_SSL_REDIRECT = _get_bool_env("DJANGO_SECURE_SSL_REDIRECT", default=True)
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    # Conservative HSTS defaults: keep disabled (0) until production HTTPS is confirmed
    # across all hosts, and opt into subdomains/preload explicitly via environment variables.
    SECURE_HSTS_SECONDS = int(os.getenv("DJANGO_SECURE_HSTS_SECONDS", "0"))
    SECURE_HSTS_INCLUDE_SUBDOMAINS = _get_bool_env(
        "DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS", default=False
    )
    SECURE_HSTS_PRELOAD = _get_bool_env("DJANGO_SECURE_HSTS_PRELOAD", default=False)


# ------------------------------------------------------------------------------
# Structured Sensitive-Data-Safe Logging & Configurable Rotation (DEP-07 / DEP-11)
# Operational assumption:
# - By default (DJANGO_LOG_TO_FILE=False), logs emit to stdout/stderr so container
#   or systemd/platform log collectors manage aggregation and retention without
#   conflicting local rotation.
# - When DJANGO_LOG_TO_FILE=True, SafeRotatingFileHandler caps local log storage
#   to LOG_MAX_BYTES * (LOG_BACKUP_COUNT + 1) (default 10 MB x 11 = 110 MB) inside
#   a non-public directory outside static/media/frontend paths.
# ------------------------------------------------------------------------------

LOG_LEVEL = os.getenv("DJANGO_LOG_LEVEL", "WARNING" if IS_PRODUCTION else "INFO").strip().upper()
if LOG_LEVEL not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
    raise ImproperlyConfigured("DJANGO_LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL.")

LOG_FORMAT = os.getenv("DJANGO_LOG_FORMAT", "json" if IS_PRODUCTION else "text").strip().lower()
if LOG_FORMAT not in {"text", "json"}:
    raise ImproperlyConfigured("DJANGO_LOG_FORMAT must be 'text' or 'json'.")

LOG_TO_FILE = _get_bool_env("DJANGO_LOG_TO_FILE", default=False)
LOG_DIR = _resolve_isolated_dir("DJANGO_LOG_DIR", BASE_DIR / "logs")
if _is_within_or_equal(LOG_DIR, MEDIA_ROOT) or _is_within_or_equal(MEDIA_ROOT, LOG_DIR):
    raise ImproperlyConfigured("DJANGO_LOG_DIR cannot overlap DJANGO_MEDIA_ROOT.")

LOG_MAX_BYTES = int(os.getenv("DJANGO_LOG_MAX_BYTES", str(10 * 1024 * 1024)))
LOG_BACKUP_COUNT = int(os.getenv("DJANGO_LOG_BACKUP_COUNT", "10"))
if LOG_MAX_BYTES <= 0:
    raise ImproperlyConfigured("DJANGO_LOG_MAX_BYTES must be positive.")
if LOG_BACKUP_COUNT < 1:
    raise ImproperlyConfigured("DJANGO_LOG_BACKUP_COUNT must be at least 1.")

_ACTIVE_LOG_HANDLERS = ["console"]
_LOGGING_HANDLERS = {
    "console": {
        "class": "logging.StreamHandler",
        "filters": ["redact_sensitive"],
        "formatter": "structured_json" if LOG_FORMAT == "json" else "api_safe",
    },
}

if LOG_TO_FILE:
    _ACTIVE_LOG_HANDLERS.append("rotating_file")
    _LOGGING_HANDLERS["rotating_file"] = {
        "()": "config.api_security.SafeRotatingFileHandler",
        "filename": str(LOG_DIR / "alimaama.log"),
        "maxBytes": LOG_MAX_BYTES,
        "backupCount": LOG_BACKUP_COUNT,
        "encoding": "utf-8",
        "delay": True,
        "filters": ["redact_sensitive"],
        "formatter": "structured_json" if LOG_FORMAT == "json" else "api_safe",
    }

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {
        "redact_sensitive": {
            "()": "config.api_security.SensitiveDataFilter",
        },
    },
    "formatters": {
        "api_safe": {
            "()": "config.api_security.SafeStructuredFormatter",
            "fmt": "[%(asctime)s] %(levelname)s %(name)s: %(message)s",
            "fmt_mode": "text",
        },
        "structured_json": {
            "()": "config.api_security.SafeStructuredFormatter",
            "fmt_mode": "json",
        },
    },
    "handlers": _LOGGING_HANDLERS,
    "loggers": {
        "studently.api": {
            "handlers": _ACTIVE_LOG_HANDLERS,
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "studently.security": {
            "handlers": _ACTIVE_LOG_HANDLERS,
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "studently.media": {
            "handlers": _ACTIVE_LOG_HANDLERS,
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "studently.backup": {
            "handlers": _ACTIVE_LOG_HANDLERS,
            "level": LOG_LEVEL,
            "propagate": False,
        },
        "django.request": {
            "handlers": _ACTIVE_LOG_HANDLERS,
            "level": "WARNING" if IS_PRODUCTION else "INFO",
            "propagate": False,
        },
        "django.security": {
            "handlers": _ACTIVE_LOG_HANDLERS,
            "level": "WARNING",
            "propagate": False,
        },
    },
}


# ------------------------------------------------------------------------------
# Demo Mode & Automatic Seeding Safety Controls (Phase 2 / DEP-13)
# ------------------------------------------------------------------------------
# Demo functionality and sample-data seeding are disabled by default across all
# environments (even when DEBUG=True) and MUST fail closed in production.
DEMO_MODE = _get_bool_env("DEMO_MODE", default=False)
ALLOW_DEMO_SEEDING = _get_bool_env("ALLOW_DEMO_SEEDING", default=False)

if (IS_PRODUCTION or not DEBUG) and DEMO_MODE:
    raise ImproperlyConfigured(
        "DEMO_MODE cannot be enabled in production or when DJANGO_DEBUG=False."
    )
if (IS_PRODUCTION or not DEBUG) and ALLOW_DEMO_SEEDING:
    raise ImproperlyConfigured(
        "ALLOW_DEMO_SEEDING cannot be enabled in production or when DJANGO_DEBUG=False."
    )


# ------------------------------------------------------------------------------
# Email & Self-Service Password Reset Configuration
# ------------------------------------------------------------------------------
# - Development defaults to Django's console backend so no real emails are sent.
# - Automated tests override EMAIL_BACKEND to locmem.EmailBackend.
# - Production defaults to SMTP and enforces strict HTTPS FRONTEND_URL,
#   non-conflicting TLS/SSL flags, finite timeouts, and verified sender checks.

from urllib.parse import urlsplit as _urlsplit
from config.email_security import validate_sender_email as _validate_sender_email

_raw_email_backend = os.getenv("EMAIL_BACKEND", "").strip()
if _raw_email_backend:
    EMAIL_BACKEND = _raw_email_backend
elif IS_PRODUCTION:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"

if IS_PRODUCTION and EMAIL_BACKEND in {
    "django.core.mail.backends.console.EmailBackend",
    "django.core.mail.backends.dummy.EmailBackend",
    "django.core.mail.backends.locmem.EmailBackend",
    "django.core.mail.backends.filebased.EmailBackend",
}:
    raise ImproperlyConfigured(
        "Development/test or file-based EMAIL_BACKEND cannot be used when DJANGO_ENV='production'."
    )

EMAIL_HOST = os.getenv("EMAIL_HOST", "" if IS_PRODUCTION else "localhost").strip()

_raw_email_port = os.getenv("EMAIL_PORT", "587").strip() or "587"
try:
    EMAIL_PORT = int(_raw_email_port)
except ValueError as exc:
    raise ImproperlyConfigured("EMAIL_PORT must be an integer from 1 to 65535.") from exc
if not 1 <= EMAIL_PORT <= 65535:
    raise ImproperlyConfigured("EMAIL_PORT must be an integer from 1 to 65535.")

EMAIL_USE_TLS = _get_bool_env("EMAIL_USE_TLS", default=IS_PRODUCTION or EMAIL_PORT == 587)
EMAIL_USE_SSL = _get_bool_env("EMAIL_USE_SSL", default=False)
if EMAIL_USE_TLS and EMAIL_USE_SSL:
    raise ImproperlyConfigured(
        "EMAIL_USE_TLS and EMAIL_USE_SSL are mutually exclusive and cannot both be True."
    )

EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "").strip()
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")

_raw_email_timeout = os.getenv("EMAIL_TIMEOUT", "10").strip() or "10"
try:
    EMAIL_TIMEOUT = int(_raw_email_timeout)
except ValueError as exc:
    raise ImproperlyConfigured("EMAIL_TIMEOUT must be an integer between 1 and 120 seconds.") from exc
if not 1 <= EMAIL_TIMEOUT <= 120:
    raise ImproperlyConfigured("EMAIL_TIMEOUT must be an integer between 1 and 120 seconds.")

DEFAULT_FROM_EMAIL = os.getenv(
    "DEFAULT_FROM_EMAIL",
    "" if IS_PRODUCTION else "AL-IMAAMA <no-reply@alimaama.local>",
)
if "\r" in DEFAULT_FROM_EMAIL or "\n" in DEFAULT_FROM_EMAIL:
    raise ImproperlyConfigured(
        "DEFAULT_FROM_EMAIL must not contain carriage-return or newline characters."
    )
DEFAULT_FROM_EMAIL = DEFAULT_FROM_EMAIL.strip()
if DEFAULT_FROM_EMAIL:
    _from_valid, _from_reason = _validate_sender_email(
        DEFAULT_FROM_EMAIL, is_production=IS_PRODUCTION
    )
    if not _from_valid:
        raise ImproperlyConfigured(f"Invalid DEFAULT_FROM_EMAIL: {_from_reason}")

SERVER_EMAIL = os.getenv("SERVER_EMAIL", DEFAULT_FROM_EMAIL)
if "\r" in SERVER_EMAIL or "\n" in SERVER_EMAIL:
    raise ImproperlyConfigured(
        "SERVER_EMAIL must not contain carriage-return or newline characters."
    )
SERVER_EMAIL = SERVER_EMAIL.strip() or DEFAULT_FROM_EMAIL
if SERVER_EMAIL:
    _server_valid, _server_reason = _validate_sender_email(
        SERVER_EMAIL, is_production=IS_PRODUCTION
    )
    if not _server_valid:
        raise ImproperlyConfigured(f"Invalid SERVER_EMAIL: {_server_reason}")

# Outbox-based asynchronous password reset delivery (separates SMTP I/O from HTTP response)
PASSWORD_RESET_USE_OUTBOX = _get_bool_env("PASSWORD_RESET_USE_OUTBOX", default=True)
_raw_outbox_retries = os.getenv("PASSWORD_RESET_OUTBOX_MAX_ATTEMPTS", "3").strip() or "3"
try:
    PASSWORD_RESET_OUTBOX_MAX_ATTEMPTS = int(_raw_outbox_retries)
except ValueError as exc:
    raise ImproperlyConfigured(
        "PASSWORD_RESET_OUTBOX_MAX_ATTEMPTS must be an integer between 1 and 10."
    ) from exc
if not 1 <= PASSWORD_RESET_OUTBOX_MAX_ATTEMPTS <= 10:
    raise ImproperlyConfigured(
        "PASSWORD_RESET_OUTBOX_MAX_ATTEMPTS must be an integer between 1 and 10."
    )

_raw_outbox_lease = os.getenv("PASSWORD_RESET_OUTBOX_LEASE_SECONDS", "300").strip() or "300"
try:
    PASSWORD_RESET_OUTBOX_LEASE_SECONDS = int(_raw_outbox_lease)
except ValueError as exc:
    raise ImproperlyConfigured(
        "PASSWORD_RESET_OUTBOX_LEASE_SECONDS must be an integer between 30 and 3600 seconds."
    ) from exc
if not 30 <= PASSWORD_RESET_OUTBOX_LEASE_SECONDS <= 3600:
    raise ImproperlyConfigured(
        "PASSWORD_RESET_OUTBOX_LEASE_SECONDS must be an integer between 30 and 3600 seconds."
    )

_raw_reset_timeout = os.getenv("PASSWORD_RESET_TIMEOUT", "1800").strip() or "1800"
try:
    PASSWORD_RESET_TIMEOUT = int(_raw_reset_timeout)
except ValueError as exc:
    raise ImproperlyConfigured("PASSWORD_RESET_TIMEOUT must be a positive integer (seconds).") from exc
if PASSWORD_RESET_TIMEOUT < 60 or PASSWORD_RESET_TIMEOUT > 86400:
    raise ImproperlyConfigured(
        "PASSWORD_RESET_TIMEOUT must be between 60 seconds (1 minute) and 86400 seconds (24 hours)."
    )

_raw_frontend_url = os.getenv(
    "FRONTEND_URL",
    "" if IS_PRODUCTION else "http://localhost:5173",
).strip().rstrip("/")

if _raw_frontend_url:
    _parsed_frontend = _urlsplit(_raw_frontend_url)
    if (
        _parsed_frontend.scheme not in {"http", "https"}
        or not _parsed_frontend.netloc
        or "*" in _raw_frontend_url
        or _parsed_frontend.query
        or _parsed_frontend.fragment
    ):
        raise ImproperlyConfigured(
            "FRONTEND_URL must be a valid origin/base URL (http/https, no wildcards, query, or fragment)."
        )
    if IS_PRODUCTION and _parsed_frontend.scheme != "https":
        raise ImproperlyConfigured(
            "FRONTEND_URL must use https:// when DJANGO_ENV='production'."
        )
FRONTEND_URL = _raw_frontend_url

# In production, if SMTP delivery settings are partially supplied (e.g., EMAIL_HOST
# or EMAIL_BACKEND explicitly configured), fail closed if required fields are missing.
if IS_PRODUCTION and (
    _raw_email_backend == "django.core.mail.backends.smtp.EmailBackend"
    or bool(EMAIL_HOST)
    or bool(EMAIL_HOST_USER)
    or bool(EMAIL_HOST_PASSWORD)
):
    if not EMAIL_HOST or EMAIL_HOST.lower() in {"localhost", "127.0.0.1", "::1"}:
        raise ImproperlyConfigured(
            "Production SMTP requires a non-local EMAIL_HOST."
        )
    if not EMAIL_HOST_USER or not EMAIL_HOST_PASSWORD:
        raise ImproperlyConfigured(
            "Production SMTP requires both EMAIL_HOST_USER and EMAIL_HOST_PASSWORD."
        )
    _prod_from_valid, _prod_from_reason = _validate_sender_email(
        DEFAULT_FROM_EMAIL, is_production=True
    )
    if not _prod_from_valid:
        raise ImproperlyConfigured(
            f"Production SMTP requires a valid DEFAULT_FROM_EMAIL: {_prod_from_reason}"
        )
    if not FRONTEND_URL or not FRONTEND_URL.startswith("https://"):
        raise ImproperlyConfigured(
            "Production password reset email delivery requires an https:// FRONTEND_URL."
        )
