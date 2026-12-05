"""
Shared email sender validation helpers for AL-IMAAMA (DEP-15).

Validates DEFAULT_FROM_EMAIL / SERVER_EMAIL consistently across settings startup,
Django deployment checks, and password reset delivery readiness checks.
"""

from email.utils import parseaddr

from django.core.exceptions import ValidationError
from django.core.validators import validate_email

RESERVED_PLACEHOLDER_DOMAINS = frozenset(
    {
        "example.com",
        "example.org",
        "example.net",
        "example.edu",
        "test.com",
    }
)

LOCAL_DISALLOWED_HOSTS = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "127.0.0.1",
        "::1",
    }
)


def _is_disallowed_production_domain(domain: str) -> bool:
    clean = (domain or "").strip().lower().rstrip(".")
    if not clean:
        return True
    if clean in LOCAL_DISALLOWED_HOSTS or clean.endswith(".local") or clean.endswith(".localhost"):
        return True
    for reserved in RESERVED_PLACEHOLDER_DOMAINS:
        if clean == reserved or clean.endswith(f".{reserved}"):
            return True
    return False


def validate_sender_email(raw_value: str, *, is_production: bool = False) -> tuple[bool, str]:
    """
    Validates a sender email string (supports 'Display Name <user@domain.tld>' and bare addresses).

    Returns (is_valid, safe_error_reason) without exposing raw credentials or sensitive env values.
    """
    if not isinstance(raw_value, str) or not raw_value.strip():
        return False, "Sender email address is not configured."

    if "\r" in raw_value or "\n" in raw_value:
        return False, "Sender email address must not contain carriage-return or newline characters."

    display_name, addr = parseaddr(raw_value.strip())
    if "\r" in display_name or "\n" in display_name:
        return False, "Sender display name must not contain carriage-return or newline characters."

    if not addr or "@" not in addr:
        return False, "Sender email address is malformed."

    # Guard against malformed display-name/angle-bracket mismatches where parseaddr
    # silently drops extra tokens or returns an invalid trailing address.
    if "<" in raw_value and not raw_value.strip().endswith(">"):
        return False, "Sender email address has malformed angle-bracket formatting."

    try:
        validate_email(addr)
    except ValidationError:
        return False, "Sender email address failed RFC email validation."

    domain = addr.rsplit("@", 1)[-1].strip().lower()
    if is_production and _is_disallowed_production_domain(domain):
        return (
            False,
            "Production sender email must use a verified institutional domain (local and reserved placeholder domains are not permitted).",
        )

    return True, ""
