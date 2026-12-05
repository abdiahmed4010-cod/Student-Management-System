"""
Custom password validators for AL-IMAAMA (Phase 2 / DEP-13).

Prevents hardcoded, documented, or weak demo/default passwords from being
accepted during account creation, admin password resets, or self-service
password changes.
"""

from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _


DISALLOWED_DEMO_PASSWORDS = frozenset(
    {
        "demo123",
        "demo123!",
        "demopass123",
        "demopass123!",
        "admin123",
        "admin123!",
        "teacher123",
        "teacher123!",
        "studently123",
        "studently123!",
        "alimaama123",
        "alimaama123!",
        "changeme123",
        "changeme123!",
        "default123",
        "default123!",
        "welcome123",
        "welcome123!",
    }
)


class DisallowDemoPasswordsValidator:
    """Rejects known hardcoded demo or default passwords regardless of case."""

    def validate(self, password, user=None):
        normalized = str(password or "").strip().lower()
        if normalized in DISALLOWED_DEMO_PASSWORDS:
            raise ValidationError(
                _("This password is a known demo or default password and is not permitted."),
                code="password_is_demo_default",
            )

    def get_help_text(self):
        return _("Your password cannot be a known demo or default password.")
