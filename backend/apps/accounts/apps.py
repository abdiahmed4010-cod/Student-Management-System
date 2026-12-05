from django.apps import AppConfig
from django.conf import settings
from django.core.checks import Error, Tags, register

from config.email_security import validate_sender_email


@register(Tags.security, deploy=True)
def check_production_email_configuration(app_configs, **kwargs):
    """Verify production email delivery and HTTPS FRONTEND_URL readiness on deploy checks."""
    errors = []
    if not getattr(settings, "IS_PRODUCTION", False):
        return errors

    frontend_url = str(getattr(settings, "FRONTEND_URL", "") or "").strip()
    if not frontend_url or not frontend_url.startswith("https://"):
        errors.append(
            Error(
                "FRONTEND_URL must be configured with https:// in production for password reset links.",
                id="accounts.E001",
            )
        )

    from_email = str(getattr(settings, "DEFAULT_FROM_EMAIL", "") or "")
    from_valid, from_reason = validate_sender_email(from_email, is_production=True)
    if not from_valid:
        errors.append(
            Error(
                f"DEFAULT_FROM_EMAIL is invalid for production: {from_reason}",
                id="accounts.E002",
            )
        )

    email_backend = str(getattr(settings, "EMAIL_BACKEND", "") or "").strip()
    if email_backend in {
        "django.core.mail.backends.console.EmailBackend",
        "django.core.mail.backends.dummy.EmailBackend",
        "django.core.mail.backends.locmem.EmailBackend",
        "django.core.mail.backends.filebased.EmailBackend",
    }:
        errors.append(
            Error(
                "EMAIL_BACKEND cannot be a console, dummy, locmem, or file-based backend in production.",
                id="accounts.E005",
            )
        )

    if email_backend == "django.core.mail.backends.smtp.EmailBackend":
        host = str(getattr(settings, "EMAIL_HOST", "") or "").strip()
        user = str(getattr(settings, "EMAIL_HOST_USER", "") or "").strip()
        password = str(getattr(settings, "EMAIL_HOST_PASSWORD", "") or "")
        if not host or host.lower() in {"localhost", "127.0.0.1", "::1"}:
            errors.append(
                Error(
                    "EMAIL_HOST must be configured to a non-local SMTP server in production.",
                    id="accounts.E003",
                )
            )
        if not user or not password:
            errors.append(
                Error(
                    "EMAIL_HOST_USER and EMAIL_HOST_PASSWORD must be configured for production SMTP.",
                    id="accounts.E004",
                )
            )

    return errors


class AccountsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.accounts"
    label = "accounts"
    verbose_name = "Accounts & Authentication"
