"""
Database-backed Outbox for Asynchronous Password Reset Email Delivery (DEP-15).

Decouples SMTP network I/O from `POST /api/v1/auth/password-reset/` so HTTP
responses return immediately without leaking account existence via SMTP latency
or failures.

Security guarantees:
- Zero raw or encrypted reset tokens are stored in database columns; tokens are
  generated just-in-time in memory by the outbox worker immediately before send.
- Deduplicates active pending/processing entries per user to prevent duplicate delivery.
- Claims pending rows atomically (`select_for_update(skip_locked=True)` on MySQL 8+
  / InnoDB) so concurrent workers cannot double-deliver.
- Enforces bounded retries (`max_attempts`) with backoff and stores only safe
  exception class names (`last_error_code`).
"""

from datetime import timedelta
import logging
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import EmailMultiAlternatives
from django.db import connection, transaction
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.accounts.models import PasswordResetOutbox, User
from apps.accounts.serializers import is_user_eligible_for_password_reset
from config.email_security import validate_sender_email

logger = logging.getLogger("studently.security")


def is_password_reset_delivery_ready() -> tuple[bool, str]:
    """
    Verifies that trusted FRONTEND_URL, validated DEFAULT_FROM_EMAIL, and
    email backend settings are safely configured.
    """
    frontend_url = str(getattr(settings, "FRONTEND_URL", "") or "").strip().rstrip("/")
    parsed = urlsplit(frontend_url)
    if (
        not frontend_url
        or parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or "*" in frontend_url
        or parsed.query
        or parsed.fragment
    ):
        return False, "FRONTEND_URL is missing or invalid."

    is_prod = bool(getattr(settings, "IS_PRODUCTION", False))
    if is_prod and parsed.scheme != "https":
        return False, "Production FRONTEND_URL must use https://."

    from_email = str(getattr(settings, "DEFAULT_FROM_EMAIL", "") or "")
    from_valid, from_reason = validate_sender_email(from_email, is_production=is_prod)
    if not from_valid:
        return False, from_reason

    email_backend = str(getattr(settings, "EMAIL_BACKEND", "") or "").strip()
    if is_prod:
        if email_backend in {
            "django.core.mail.backends.console.EmailBackend",
            "django.core.mail.backends.dummy.EmailBackend",
            "django.core.mail.backends.locmem.EmailBackend",
            "django.core.mail.backends.filebased.EmailBackend",
        }:
            return False, "Production EMAIL_BACKEND cannot be a dev/test or file-based backend."
        if email_backend == "django.core.mail.backends.smtp.EmailBackend":
            host = str(getattr(settings, "EMAIL_HOST", "") or "").strip()
            user = str(getattr(settings, "EMAIL_HOST_USER", "") or "").strip()
            password = str(getattr(settings, "EMAIL_HOST_PASSWORD", "") or "")
            if not host or host.lower() in {"localhost", "127.0.0.1", "::1"}:
                return False, "Production EMAIL_HOST is missing or points to localhost."
            if not user or not password:
                return False, "Production SMTP credentials are not configured."

    return True, ""


def build_password_reset_url(uid: str, token: str) -> str:
    """
    Constructs the frontend hash-route reset URL strictly from settings.FRONTEND_URL.
    Never derives scheme or host from request headers (prevents Host Header Injection).
    """
    base_url = str(getattr(settings, "FRONTEND_URL", "") or "").strip().rstrip("/")
    qs = urlencode({"uid": uid, "token": token})
    return f"{base_url}/#reset-password?{qs}"


def send_password_reset_email_for_user(user: User) -> None:
    """
    Generates a fresh short-lived reset token in memory and dispatches both
    plain-text and HTML password reset emails to `user.email`.
    """
    uid = urlsafe_base64_encode(force_bytes(str(user.pk)))
    token = default_token_generator.make_token(user)
    reset_url = build_password_reset_url(uid, token)
    expiry_seconds = int(getattr(settings, "PASSWORD_RESET_TIMEOUT", 1800))
    expiry_minutes = max(1, expiry_seconds // 60)

    context = {
        "reset_url": reset_url,
        "expiry_minutes": expiry_minutes,
    }
    subject = render_to_string(
        "accounts/emails/password_reset_subject.txt", context
    ).strip()
    text_body = render_to_string(
        "accounts/emails/password_reset_email.txt", context
    )
    html_body = render_to_string(
        "accounts/emails/password_reset_email.html", context
    )

    msg = EmailMultiAlternatives(
        subject=subject,
        body=text_body,
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=[user.email],
    )
    msg.attach_alternative(html_body, "text/html")
    msg.send(fail_silently=False)


def _get_outbox_lease_seconds() -> int:
    raw = int(getattr(settings, "PASSWORD_RESET_OUTBOX_LEASE_SECONDS", 300))
    return max(1, raw)


def enqueue_password_reset_email(user: User) -> tuple[PasswordResetOutbox, bool]:
    """
    Enqueues a password reset delivery job for `user` in the outbox table.
    Deduplicates active unexpired pending rows and non-stale processing rows
    for the same user to prevent duplicate email delivery, while never letting
    a stale crashed-worker processing row block a new reset request.
    """
    now = timezone.now()
    expiry_seconds = int(getattr(settings, "PASSWORD_RESET_TIMEOUT", 1800))
    max_attempts = int(getattr(settings, "PASSWORD_RESET_OUTBOX_MAX_ATTEMPTS", 3))
    stale_before = now - timedelta(seconds=_get_outbox_lease_seconds())

    with transaction.atomic():
        existing = (
            PasswordResetOutbox.objects.select_for_update()
            .filter(
                Q(status=PasswordResetOutbox.STATUS_PENDING)
                | Q(
                    status=PasswordResetOutbox.STATUS_PROCESSING,
                    updated_at__gt=stale_before,
                ),
                user=user,
                expires_at__gt=now,
            )
            .first()
        )
        if existing is not None:
            return existing, False

        entry = PasswordResetOutbox.objects.create(
            user=user,
            status=PasswordResetOutbox.STATUS_PENDING,
            attempts=0,
            max_attempts=max_attempts,
            next_attempt_at=now,
            expires_at=now + timedelta(seconds=expiry_seconds),
        )
        return entry, True


def reclaim_stale_processing_entries(*, batch_size: int = 50) -> dict[str, int]:
    """
    Lease-based crash recovery for outbox entries left in `processing` past
    `PASSWORD_RESET_OUTBOX_LEASE_SECONDS`.

    - Non-stale `processing` entries (`updated_at > now - lease`) are untouched.
    - Expired entries or entries superseded by a newer active/sent request for
      the same user are marked `expired` (never sent).
    - Entries that have reached `max_attempts` become `failed`.
    - Remaining stale entries are returned to `pending` with bounded backoff.
    - Uses `select_for_update(skip_locked=True)` where supported to prevent
      concurrent workers from reclaiming the same row simultaneously.
    """
    stats = {"reclaimed": 0, "expired": 0, "failed": 0}
    now = timezone.now()
    stale_before = now - timedelta(seconds=_get_outbox_lease_seconds())
    lock_kwargs = (
        {"skip_locked": True}
        if getattr(connection.features, "has_select_for_update_skip_locked", False)
        else {}
    )

    with transaction.atomic():
        stale_entries = list(
            PasswordResetOutbox.objects.select_for_update(**lock_kwargs)
            .filter(
                status=PasswordResetOutbox.STATUS_PROCESSING,
                updated_at__lte=stale_before,
            )
            .order_by("updated_at")[:batch_size]
        )
        if not stale_entries:
            return stats

        for entry in stale_entries:
            user = entry.user
            superseded = PasswordResetOutbox.objects.filter(
                user_id=entry.user_id,
                created_at__gt=entry.created_at,
                status__in=[
                    PasswordResetOutbox.STATUS_PENDING,
                    PasswordResetOutbox.STATUS_PROCESSING,
                    PasswordResetOutbox.STATUS_SENT,
                ],
            ).exists()

            if (
                entry.expires_at <= now
                or superseded
                or not is_user_eligible_for_password_reset(user)
            ):
                entry.status = PasswordResetOutbox.STATUS_EXPIRED
                entry.last_error_code = ""
                entry.save(update_fields=["status", "last_error_code", "updated_at"])
                stats["expired"] += 1
                logger.warning(
                    "Expired stale password reset outbox entry outbox_id=%s user_id=%s",
                    entry.id,
                    entry.user_id,
                )
                continue

            entry.attempts += 1
            entry.last_error_code = "WorkerLeaseExpired"
            if entry.attempts >= entry.max_attempts:
                entry.status = PasswordResetOutbox.STATUS_FAILED
                stats["failed"] += 1
            else:
                entry.status = PasswordResetOutbox.STATUS_PENDING
                entry.next_attempt_at = now + timedelta(seconds=60 * entry.attempts)
                stats["reclaimed"] += 1

            entry.save(
                update_fields=[
                    "status",
                    "attempts",
                    "next_attempt_at",
                    "last_error_code",
                    "updated_at",
                ]
            )
            logger.warning(
                "Reclaimed stale password reset outbox entry outbox_id=%s user_id=%s status=%s attempts=%s",
                entry.id,
                entry.user_id,
                entry.status,
                entry.attempts,
            )

    return stats


def _claim_due_outbox_entries(batch_size: int) -> list[PasswordResetOutbox]:
    """Atomically claims due pending outbox rows to prevent duplicate worker delivery."""
    now = timezone.now()
    lock_kwargs = (
        {"skip_locked": True}
        if getattr(connection.features, "has_select_for_update_skip_locked", False)
        else {}
    )
    with transaction.atomic():
        qs = (
            PasswordResetOutbox.objects.select_for_update(**lock_kwargs)
            .filter(
                status=PasswordResetOutbox.STATUS_PENDING,
                next_attempt_at__lte=now,
            )
            .order_by("next_attempt_at", "created_at")[:batch_size]
        )
        claimed = list(qs)
        if not claimed:
            return []
        claimed_ids = [item.id for item in claimed]
        PasswordResetOutbox.objects.filter(id__in=claimed_ids).update(
            status=PasswordResetOutbox.STATUS_PROCESSING,
            updated_at=now,
        )
        return list(
            PasswordResetOutbox.objects.select_related("user", "user__teacher").filter(
                id__in=claimed_ids
            )
        )


def process_password_reset_outbox_batch(*, batch_size: int = 20) -> dict[str, int]:
    """
    Reclaims stale processing entries (lease recovery), then claims and processes
    up to `batch_size` due PasswordResetOutbox records.
    Returns summary counters without logging tokens, URLs, or credentials.
    """
    reclaim_stats = reclaim_stale_processing_entries(batch_size=batch_size)
    stats = {
        "processed": 0,
        "sent": 0,
        "retried": 0,
        "failed": reclaim_stats["failed"],
        "expired": reclaim_stats["expired"],
        "reclaimed": reclaim_stats["reclaimed"],
    }
    entries = _claim_due_outbox_entries(batch_size)
    if not entries:
        return stats

    for entry in entries:
        stats["processed"] += 1
        now = timezone.now()
        user = entry.user

        if entry.expires_at <= now or not is_user_eligible_for_password_reset(user):
            entry.status = PasswordResetOutbox.STATUS_EXPIRED
            entry.last_error_code = ""
            entry.save(update_fields=["status", "last_error_code", "updated_at"])
            stats["expired"] += 1
            continue

        ready, reason = is_password_reset_delivery_ready()
        if not ready:
            logger.error("Password reset outbox delivery aborted: %s", reason)
            entry.attempts += 1
            entry.last_error_code = "EmailConfigurationError"
            if entry.attempts >= entry.max_attempts:
                entry.status = PasswordResetOutbox.STATUS_FAILED
                stats["failed"] += 1
            else:
                entry.status = PasswordResetOutbox.STATUS_PENDING
                entry.next_attempt_at = now + timedelta(seconds=60 * entry.attempts)
                stats["retried"] += 1
            entry.save(
                update_fields=[
                    "status",
                    "attempts",
                    "next_attempt_at",
                    "last_error_code",
                    "updated_at",
                ]
            )
            continue

        try:
            send_password_reset_email_for_user(user)
        except Exception as exc:
            err_code = type(exc).__name__[:100]
            logger.error(
                "Password reset outbox delivery failed for outbox_id=%s user_id=%s (%s)",
                entry.id,
                user.id,
                err_code,
            )
            entry.attempts += 1
            entry.last_error_code = err_code
            if entry.attempts >= entry.max_attempts:
                entry.status = PasswordResetOutbox.STATUS_FAILED
                stats["failed"] += 1
            else:
                entry.status = PasswordResetOutbox.STATUS_PENDING
                entry.next_attempt_at = now + timedelta(seconds=60 * entry.attempts)
                stats["retried"] += 1
            entry.save(
                update_fields=[
                    "status",
                    "attempts",
                    "next_attempt_at",
                    "last_error_code",
                    "updated_at",
                ]
            )
            continue

        entry.status = PasswordResetOutbox.STATUS_SENT
        entry.sent_at = timezone.now()
        entry.last_error_code = ""
        entry.save(update_fields=["status", "sent_at", "last_error_code", "updated_at"])
        stats["sent"] += 1

    return stats
