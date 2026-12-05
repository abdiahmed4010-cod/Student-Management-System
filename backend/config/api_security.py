"""
API error sanitization, sensitive-data redaction, and safe structured logging
for AL-IMAAMA (Phase 2 / DEP-07 & DEP-11).

Ensures:
- Passwords, JWT access/refresh tokens, Bearer Authorization headers, cookies,
  SECRET_KEY, signing keys, and database credentials are redacted from log output,
  including nested dictionaries, structured logging arguments, extra attributes,
  and formatted exception text.
- Unexpected server errors are logged with safe diagnostic metadata (view, method,
  path, exception class) without logging request bodies, credentials, or PII.
- Production HTTP responses never expose raw Python tracebacks.
- Optional local rotating log files enforce safe file permissions where supported.
"""

from datetime import datetime, timezone
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re

logger = logging.getLogger("studently.api")

_SENSITIVE_FIELD_NAMES = (
    r"password|passwd|pwd|current_?password|new_?password|confirm_?password|"
    r"db_?password|db_?pass|database_?password|mysql_?pwd|"
    r"email_?host_?password|smtp_?password|smtp_?pass|mail_?password|"
    r"secret_?key|django_?secret_?key|signing_?key|jwt_?signing_?key|"
    r"api_?key|client_?secret|private_?key|"
    r"access_?token|refresh_?token|id_?token|reset_?token|password_?reset_?token|"
    r"uidb64|reset_?url|reset_?link|access|refresh|token|jwt|"
    r"authorization|cookie|set[-_]cookie|alimaama_refresh_token|"
    r"sessionid|csrftoken|x-csrf-?token|database_?url|db_?url"
)

_SENSITIVE_KEY_RE = re.compile(rf"^(?:{_SENSITIVE_FIELD_NAMES})$", re.IGNORECASE)

_SENSITIVE_PATTERNS = [
    # Database / service connection URIs containing user:password@host
    (
        re.compile(
            r"(?i)\b((?:mysql|mariadb|postgres|postgresql|redis|amqp|mongodb|smtp|smtps)(?:\+[a-z0-9_]+)?://)([^:@/\s]+):([^@\s/]+)@"
        ),
        r"\1[REDACTED]:[REDACTED]@",
    ),
    # Password reset URLs containing uid/uidb64/token/reset_token query parameters (any order)
    (
        re.compile(
            r"(?i)([?&](?:uid|uidb64|token|reset_token)=)(?!\[REDACTED\])[^\s\"'&#\]]+"
        ),
        r"\1[REDACTED]",
    ),
    # Bearer / JWT Authorization values
    (
        re.compile(
            r"(?i)(Bearer\s+)[A-Za-z0-9\-_=]+\.[A-Za-z0-9\-_=]+\.?[A-Za-z0-9\-_.+/=]*"
        ),
        r"\1[REDACTED]",
    ),
    (re.compile(r"(?i)(Bearer\s+)[^\s\"',;]+"), r"\1[REDACTED]"),
    # Bare 3-part JWT tokens (header.payload.signature starting with eyJ)
    (
        re.compile(r"\beyJ[A-Za-z0-9\-_]{6,}\.eyJ[A-Za-z0-9\-_]{6,}\.[A-Za-z0-9\-_]{6,}\b"),
        "[REDACTED]",
    ),
    # Quoted JSON / key-value secret fields (handles values containing spaces)
    (
        re.compile(
            rf'(?i)(["\']?(?:{_SENSITIVE_FIELD_NAMES})["\']?\s*[:=]\s*)(["\'])([^"\']+)\2'
        ),
        r"\1\2[REDACTED]\2",
    ),
    # Unquoted key-value / header / cookie secret fields
    (
        re.compile(
            rf'(?i)(["\']?(?:{_SENSITIVE_FIELD_NAMES})["\']?\s*[:=]\s*)(?!\[REDACTED\])([^\s"\',;}}\]]+)'
        ),
        r"\1[REDACTED]",
    ),
]

_STANDARD_LOG_RECORD_ATTRS = frozenset(
    {
        "args",
        "asctime",
        "created",
        "exc_info",
        "exc_text",
        "filename",
        "funcName",
        "levelname",
        "levelno",
        "lineno",
        "module",
        "msecs",
        "message",
        "msg",
        "name",
        "pathname",
        "process",
        "processName",
        "relativeCreated",
        "stack_info",
        "taskName",
        "thread",
        "threadName",
    }
)


def _active_runtime_secrets() -> tuple[str, ...]:
    """Collect active runtime secret strings (when Django settings are configured) for literal scrubbing."""
    secrets: list[str] = []
    try:
        from django.conf import settings

        if not settings.configured:
            return ()
        candidates = [
            getattr(settings, "SECRET_KEY", None),
            (getattr(settings, "SIMPLE_JWT", None) or {}).get("SIGNING_KEY"),
            ((getattr(settings, "DATABASES", None) or {}).get("default") or {}).get("PASSWORD"),
        ]
        for val in candidates:
            if isinstance(val, str) and len(val.strip()) >= 8:
                secrets.append(val.strip())

        # Preserve exact EMAIL_HOST_PASSWORD (including leading/trailing whitespace and short secrets)
        smtp_password = getattr(settings, "EMAIL_HOST_PASSWORD", None)
        if isinstance(smtp_password, str) and len(smtp_password) > 0:
            secrets.append(smtp_password)
            stripped_smtp = smtp_password.strip()
            if stripped_smtp and stripped_smtp != smtp_password and len(stripped_smtp) >= 4:
                secrets.append(stripped_smtp)
    except Exception:
        return ()
    # Longest first to avoid partial substring mismatches
    return tuple(sorted(set(secrets), key=len, reverse=True))


def is_sensitive_key(key) -> bool:
    """Return True when a structured field name represents a credential, token, or secret."""
    if not isinstance(key, str):
        return False
    cleaned = key.strip().replace(" ", "_")
    return bool(_SENSITIVE_KEY_RE.fullmatch(cleaned))


def redact_sensitive_text(text: str) -> str:
    """Redacts credentials, tokens, cookies, DB URIs, and runtime secrets from a string."""
    if not isinstance(text, str) or not text:
        return text
    sanitized = text
    for secret in _active_runtime_secrets():
        if secret in sanitized:
            sanitized = sanitized.replace(secret, "[REDACTED]")
    for pattern, replacement in _SENSITIVE_PATTERNS:
        sanitized = pattern.sub(replacement, sanitized)
    return sanitized


def redact_structured_value(value, *, _depth: int = 0):
    """Recursively redacts sensitive keys and secret patterns in nested dicts, lists, and tuples."""
    if _depth > 8:
        return "[TRUNCATED]"
    if isinstance(value, str):
        return redact_sensitive_text(value)
    if isinstance(value, dict):
        cleaned = {}
        for k, v in value.items():
            if is_sensitive_key(str(k)):
                cleaned[k] = "[REDACTED]"
            else:
                cleaned[k] = redact_structured_value(v, _depth=_depth + 1)
        return cleaned
    if isinstance(value, list):
        return [redact_structured_value(item, _depth=_depth + 1) for item in value]
    if isinstance(value, tuple):
        return tuple(redact_structured_value(item, _depth=_depth + 1) for item in value)
    if isinstance(value, set):
        return {redact_structured_value(item, _depth=_depth + 1) for item in value}
    return value


class SensitiveDataFilter(logging.Filter):
    """
    Logging filter that strips passwords, JWTs, cookies, SECRET_KEY, DB credentials,
    and authorization secrets from log messages, structured args, extra fields, and exc_text.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            # 1. Redact structured args before message interpolation
            if record.args:
                if isinstance(record.args, dict):
                    record.args = redact_structured_value(record.args)
                elif isinstance(record.args, tuple):
                    record.args = tuple(redact_structured_value(a) for a in record.args)
                else:
                    record.args = redact_structured_value(record.args)

            # 2. Redact raw msg and final formatted message
            if isinstance(record.msg, (dict, list, tuple)):
                record.msg = redact_structured_value(record.msg)
            rendered = record.getMessage()
            redacted = redact_sensitive_text(rendered)
            if redacted != rendered:
                record.msg = redacted
                record.args = ()

            # 3. Redact any custom structured `extra` fields on the record
            for attr_name in list(record.__dict__.keys()):
                if attr_name in _STANDARD_LOG_RECORD_ATTRS or attr_name.startswith("_"):
                    continue
                if is_sensitive_key(attr_name):
                    setattr(record, attr_name, "[REDACTED]")
                else:
                    setattr(
                        record,
                        attr_name,
                        redact_structured_value(getattr(record, attr_name)),
                    )

            # 4. Redact formatted exception text if present
            if record.exc_text:
                record.exc_text = redact_sensitive_text(record.exc_text)
        except Exception:
            pass
        return True


class SafeStructuredFormatter(logging.Formatter):
    """
    Structured log formatter supporting `json` (machine-readable JSON lines) and `text`.
    Applies sensitive-data redaction to both rendered messages and custom extra fields.
    """

    def __init__(self, fmt=None, datefmt=None, style="%", *, fmt_mode="text"):
        super().__init__(fmt=fmt, datefmt=datefmt, style=style)
        self.fmt_mode = (fmt_mode or "text").strip().lower()

    def format(self, record: logging.LogRecord) -> str:
        if self.fmt_mode == "json":
            message = redact_sensitive_text(record.getMessage())
            payload = {
                "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
                "level": record.levelname,
                "logger": record.name,
                "message": message,
            }
            extras = {}
            for attr_name, attr_val in record.__dict__.items():
                if attr_name in _STANDARD_LOG_RECORD_ATTRS or attr_name.startswith("_"):
                    continue
                extras[attr_name] = "[REDACTED]" if is_sensitive_key(attr_name) else redact_structured_value(attr_val)
            if extras:
                payload["extra"] = extras
            if record.exc_info:
                payload["exception"] = redact_sensitive_text(self.formatException(record.exc_info))
            return json.dumps(payload, default=str, ensure_ascii=False)

        formatted = super().format(record)
        return redact_sensitive_text(formatted)


class SafeRotatingFileHandler(RotatingFileHandler):
    """RotatingFileHandler that ensures parent directory creation and 0600 permissions on POSIX."""

    def _open(self):
        parent = os.path.dirname(os.path.abspath(self.baseFilename))
        if parent:
            os.makedirs(parent, mode=0o750, exist_ok=True)
        stream = super()._open()
        try:
            if os.name != "nt":
                os.chmod(self.baseFilename, 0o600)
        except OSError:
            pass
        return stream


def sanitized_exception_handler(exc, context):
    """
    DRF exception handler that delegates standard DRF errors while catching unexpected
    server exceptions in production without leaking tracebacks or sensitive request bodies.
    """
    from django.conf import settings
    from rest_framework import status
    from rest_framework.response import Response
    from rest_framework.views import exception_handler as drf_exception_handler

    response = drf_exception_handler(exc, context)
    if response is not None:
        return response

    request = context.get("request")
    view = context.get("view")
    view_name = view.__class__.__name__ if view is not None else "UnknownView"
    method = getattr(request, "method", "UNKNOWN")
    path = getattr(request, "path", "UNKNOWN")

    logger.error(
        "Unhandled API exception %s in %s (%s %s)",
        exc.__class__.__name__,
        view_name,
        method,
        path,
        extra={
            "event": "unhandled_api_exception",
            "exception_class": exc.__class__.__name__,
            "view": view_name,
            "method": method,
            "path": path,
        },
    )

    if settings.DEBUG:
        return None

    return Response(
        {"detail": "An unexpected server error occurred."},
        status=status.HTTP_500_INTERNAL_SERVER_ERROR,
    )
