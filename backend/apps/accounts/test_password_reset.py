"""
Comprehensive Automated Security & Functional Tests for Email-Based
Self-Service Forgot Password & Reset Password in AL-IMAAMA (including DEP-15 hardening).

Uses isolated in-memory SQLite (via test runner) and Django's locmem EmailBackend.
Never sends real emails or modifies live databases.
Note: SQLite tests cannot prove MySQL/InnoDB row-level lock contention under concurrency;
that requires dedicated MySQL 8/InnoDB staging verification.
"""

from datetime import date, timedelta
from io import StringIO
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.conf import settings as django_settings
from django.contrib.auth.tokens import default_token_generator
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import OperationalError, connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import status
from rest_framework.test import APIClient

from apps.academics.models import Teacher
from apps.accounts.apps import check_production_email_configuration
from apps.accounts.models import PasswordResetOutbox, User
from apps.accounts.password_reset_outbox import (
    _claim_due_outbox_entries,
    enqueue_password_reset_email,
    process_password_reset_outbox_batch,
    reclaim_stale_processing_entries,
)
from apps.accounts.views import PasswordResetRequestView
from config.api_security import SensitiveDataFilter, redact_sensitive_text, redact_structured_value
from config.email_security import validate_sender_email


def _extract_uid_token_from_email(email_message):
    """Extract (url, uid, token) from a password reset email body."""
    match = re.search(r"https?://[^\s\"'<>]+#reset-password\?[^\s\"'<>]+", email_message.body)
    assert match, f"No reset URL found in email body: {email_message.body}"
    reset_url = match.group(0)
    fragment = urlsplit(reset_url).fragment
    _, qs = fragment.split("?", 1)
    params = parse_qs(qs)
    return reset_url, params["uid"][0], params["token"][0]


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="AL-IMAAMA <no-reply@alimaama.org>",
    FRONTEND_URL="https://portal.alimaama.org",
    PASSWORD_RESET_TIMEOUT=1800,
    PASSWORD_RESET_USE_OUTBOX=True,
    PASSWORD_RESET_OUTBOX_MAX_ATTEMPTS=3,
)
class PasswordResetFlowTests(TestCase):
    """End-to-end tests for /api/v1/auth/password-reset/ and /api/v1/auth/password-reset/confirm/."""

    def setUp(self):
        cache.clear()
        mail.outbox = []
        self.client = APIClient()

        self.admin_user = User.objects.create_user(
            email="admin.reset@alimaama.org",
            full_name="System Admin",
            password="InitialStrongPassword!2026",
            role="ADMIN",
            status="Active",
            is_active=True,
        )

        self.active_teacher_profile = Teacher.objects.create(
            full_name="Active Teacher",
            email="teacher.reset@alimaama.org",
            account_status="Active",
            joined_date=date(2026, 1, 15),
        )
        self.teacher_user = User.objects.create_user(
            email="teacher.reset@alimaama.org",
            full_name="Active Teacher",
            password="TeacherStrongPassword!2026",
            role="TEACHER",
            status="Active",
            is_active=True,
            teacher=self.active_teacher_profile,
        )

        self.inactive_user = User.objects.create_user(
            email="inactive.user@alimaama.org",
            full_name="Inactive Staff",
            password="InactiveStrongPassword!2026",
            role="ADMIN",
            status="Deactivated",
            is_active=False,
        )

        self.deactivated_teacher_profile = Teacher.objects.create(
            full_name="Deactivated Teacher",
            email="deactivated.teacher@alimaama.org",
            account_status="Deactivated",
            joined_date=date(2026, 1, 15),
        )
        self.deactivated_teacher_user = User.objects.create_user(
            email="deactivated.teacher@alimaama.org",
            full_name="Deactivated Teacher",
            password="DeactivatedTeacherPass!2026",
            role="TEACHER",
            status="Active",
            is_active=True,
            teacher=self.deactivated_teacher_profile,
        )

        self.unlinked_teacher = Teacher.objects.create(
            full_name="Unlinked Teacher",
            email="unlinked.teacher@alimaama.org",
            account_status="Active",
            joined_date=date(2026, 1, 15),
        )

    def tearDown(self):
        cache.clear()

    def _request_and_deliver(self, email, **extra_headers):
        resp = self.client.post(
            "/api/v1/auth/password-reset/",
            {"email": email},
            format="json",
            **extra_headers,
        )
        process_password_reset_outbox_batch()
        return resp

    # 1. Outbox decouples HTTP response from SMTP delivery; worker delivers plain-text + HTML
    def test_eligible_admin_and_teacher_enqueue_without_blocking_smtp_and_worker_delivers(self):
        for user in (self.admin_user, self.teacher_user):
            mail.outbox = []
            with patch(
                "apps.accounts.password_reset_outbox.EmailMultiAlternatives.send",
                side_effect=AssertionError("HTTP request must NOT call SMTP synchronously"),
            ):
                resp = self.client.post(
                    "/api/v1/auth/password-reset/",
                    {"email": f"  {user.email.upper()}  "},
                    format="json",
                )
            self.assertEqual(resp.status_code, status.HTTP_200_OK)
            self.assertTrue(resp.data["success"])
            self.assertEqual(resp.data["detail"], PasswordResetRequestView.GENERIC_DETAIL)
            self.assertEqual(resp.headers.get("Cache-Control"), "no-store")
            self.assertEqual(len(mail.outbox), 0)

            entry = PasswordResetOutbox.objects.get(user=user)
            self.assertEqual(entry.status, PasswordResetOutbox.STATUS_PENDING)
            # Ensure no raw token or URL fields exist on the outbox model
            field_names = {f.name for f in PasswordResetOutbox._meta.get_fields()}
            self.assertNotIn("token", field_names)
            self.assertNotIn("reset_token", field_names)
            self.assertNotIn("reset_url", field_names)

            # Process via management command --once
            out = StringIO()
            call_command("process_password_reset_outbox", once=True, stdout=out)
            self.assertIn("sent=1", out.getvalue())

            entry.refresh_from_db()
            self.assertEqual(entry.status, PasswordResetOutbox.STATUS_SENT)
            self.assertIsNotNone(entry.sent_at)

            self.assertEqual(len(mail.outbox), 1)
            msg = mail.outbox[0]
            self.assertEqual(msg.to, [user.email])
            self.assertEqual(msg.from_email, "AL-IMAAMA <no-reply@alimaama.org>")
            self.assertIn("AL-IMAAMA", msg.subject)
            self.assertIn("MADARASATUL AL-IMAAM", msg.body)
            self.assertIn("30 minutes", msg.body)
            self.assertIn("ignore this email", msg.body.lower())
            self.assertIn("do not share", msg.body.lower())
            self.assertEqual(len(msg.alternatives), 1)
            html_content, mime = msg.alternatives[0]
            self.assertEqual(mime, "text/html")
            self.assertIn("MADARASATUL AL-IMAAM", html_content)
            self.assertIn("AL-IMAAMA", html_content)
            self.assertIn("30 minutes", html_content)

    # 1b. Duplicate delivery is prevented & bounded retries preserve existing valid tokens
    def test_outbox_prevents_duplicate_delivery_and_handles_bounded_retries_safely(self):
        # Two requests before worker runs should deduplicate to a single outbox row
        r1 = self.client.post(
            "/api/v1/auth/password-reset/",
            {"email": self.admin_user.email},
            format="json",
        )
        r2 = self.client.post(
            "/api/v1/auth/password-reset/",
            {"email": self.admin_user.email},
            format="json",
        )
        self.assertEqual(r1.status_code, status.HTTP_200_OK)
        self.assertEqual(r2.status_code, status.HTTP_200_OK)
        self.assertEqual(PasswordResetOutbox.objects.filter(user=self.admin_user).count(), 1)

        # Deliver once and verify second worker pass does not duplicate
        stats1 = process_password_reset_outbox_batch()
        stats2 = process_password_reset_outbox_batch()
        self.assertEqual(stats1["sent"], 1)
        self.assertEqual(stats2["processed"], 0)
        self.assertEqual(len(mail.outbox), 1)
        _, prior_uid, prior_token = _extract_uid_token_from_email(mail.outbox[0])

        # New request whose SMTP fails repeatedly hits bounded retry cap (3) without invalidating prior valid token
        PasswordResetOutbox.objects.create(
            user=self.admin_user,
            status=PasswordResetOutbox.STATUS_PENDING,
            max_attempts=2,
            next_attempt_at=timezone.now() - timedelta(seconds=5),
            expires_at=timezone.now() + timedelta(minutes=30),
        )
        with patch(
            "apps.accounts.password_reset_outbox.EmailMultiAlternatives.send",
            side_effect=RuntimeError("SMTP AUTH failed: smtp_password=SecretSmtp!99"),
        ):
            with self.assertLogs("studently.security", level="ERROR") as captured:
                s1 = process_password_reset_outbox_batch()
                self.assertEqual(s1["retried"], 1)
                entry = PasswordResetOutbox.objects.filter(
                    user=self.admin_user, status=PasswordResetOutbox.STATUS_PENDING
                ).first()
                self.assertIsNotNone(entry)
                self.assertEqual(entry.attempts, 1)
                self.assertEqual(entry.last_error_code, "RuntimeError")
                # Force next_attempt_at to due and fail final attempt
                entry.next_attempt_at = timezone.now() - timedelta(seconds=1)
                entry.save(update_fields=["next_attempt_at"])
                s2 = process_password_reset_outbox_batch()
                self.assertEqual(s2["failed"], 1)

        joined_logs = "\n".join(captured.output)
        self.assertNotIn("SecretSmtp!99", joined_logs)

        # Prior valid token is STILL valid because failed delivery never mutated user.password
        self.assertTrue(default_token_generator.check_token(self.admin_user, prior_token))
        self.assertTrue(prior_uid)

    # 1c. Outbox enqueue failure does not reveal account existence
    def test_outbox_enqueue_failure_returns_identical_generic_200(self):
        with patch(
            "apps.accounts.views.enqueue_password_reset_email",
            side_effect=RuntimeError("DB queue unavailable"),
        ):
            with self.assertLogs("studently.security", level="ERROR"):
                resp = self.client.post(
                    "/api/v1/auth/password-reset/",
                    {"email": self.admin_user.email},
                    format="json",
                )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["detail"], PasswordResetRequestView.GENERIC_DETAIL)

    # 2. Unknown email receives the same generic response
    def test_unknown_email_receives_identical_generic_response_and_no_email(self):
        resp = self._request_and_deliver("nonexistent.person@alimaama.org")
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data["success"])
        self.assertEqual(resp.data["detail"], PasswordResetRequestView.GENERIC_DETAIL)
        self.assertEqual(len(mail.outbox), 0)
        self.assertEqual(PasswordResetOutbox.objects.count(), 0)

    # 3. Inactive account does not receive an email
    def test_inactive_account_does_not_receive_email(self):
        resp = self._request_and_deliver(self.inactive_user.email)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["detail"], PasswordResetRequestView.GENERIC_DETAIL)
        self.assertEqual(len(mail.outbox), 0)

    # 4. Deactivated Teacher account cannot reset its password
    def test_deactivated_teacher_cannot_request_or_confirm_reset(self):
        req_resp = self._request_and_deliver(self.deactivated_teacher_user.email)
        self.assertEqual(req_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)

        uid = urlsafe_base64_encode(force_bytes(str(self.deactivated_teacher_user.pk)))
        token = default_token_generator.make_token(self.deactivated_teacher_user)
        confirm_resp = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "BrandNewStrongPassword!2027",
                "confirm_password": "BrandNewStrongPassword!2027",
            },
            format="json",
        )
        self.assertEqual(confirm_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.deactivated_teacher_user.refresh_from_db()
        self.assertTrue(self.deactivated_teacher_user.check_password("DeactivatedTeacherPass!2026"))

    # 5. Unlinked Teacher profile does not accidentally grant access
    def test_unlinked_teacher_profile_receives_no_email_and_no_access(self):
        resp = self._request_and_deliver(self.unlinked_teacher.email)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 0)

    # 6. Reset email contains configured FRONTEND_URL and ignores spoofed headers
    def test_reset_link_uses_configured_frontend_url_not_request_headers(self):
        resp = self._request_and_deliver(
            self.admin_user.email,
            HTTP_HOST="localhost:8000",
            HTTP_ORIGIN="https://evil.attacker.example",
            HTTP_REFERER="https://evil.attacker.example/phish",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(len(mail.outbox), 1)
        reset_url, uid, token = _extract_uid_token_from_email(mail.outbox[0])
        self.assertTrue(reset_url.startswith("https://portal.alimaama.org/#reset-password?"))
        self.assertNotIn("localhost:8000", reset_url)
        self.assertNotIn("evil.attacker.example", reset_url)
        self.assertNotIn("&amp;", reset_url)
        self.assertTrue(uid)
        self.assertTrue(token)

    # 7. Reset token expires after 30 minutes (1800 seconds)
    def test_reset_token_expires_after_30_minutes(self):
        self._request_and_deliver(self.admin_user.email)
        _, uid, token = _extract_uid_token_from_email(mail.outbox[0])

        real_now = default_token_generator._now
        future_now = lambda: real_now() + timedelta(seconds=1860)
        with patch.object(default_token_generator, "_now", side_effect=future_now):
            confirm_resp = self.client.post(
                "/api/v1/auth/password-reset/confirm/",
                {
                    "uid": uid,
                    "token": token,
                    "new_password": "ExpiredAttemptPass!2027",
                    "confirm_password": "ExpiredAttemptPass!2027",
                },
                format="json",
            )
        self.assertEqual(confirm_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.admin_user.refresh_from_db()
        self.assertTrue(self.admin_user.check_password("InitialStrongPassword!2026"))

    # 8. Invalid token or uid is rejected
    def test_invalid_token_and_uid_are_rejected(self):
        uid = urlsafe_base64_encode(force_bytes(str(self.admin_user.pk)))
        for bad_uid, bad_token in [
            (uid, "invalid-token-value"),
            ("not-valid-base64!!!", "invalid-token"),
            (urlsafe_base64_encode(force_bytes("00000000-0000-0000-0000-000000000000")), "abc-123"),
        ]:
            resp = self.client.post(
                "/api/v1/auth/password-reset/confirm/",
                {
                    "uid": bad_uid,
                    "token": bad_token,
                    "new_password": "ValidStrongPassword!2027",
                    "confirm_password": "ValidStrongPassword!2027",
                },
                format="json",
            )
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

    # 9, 13, 14, 15 + Lock Scope. Successful reset changes password, locks ONLY User row, revokes only target user's refresh tokens, blocks reuse
    def test_successful_reset_locks_only_user_row_revokes_refresh_tokens_and_blocks_reuse(self):
        admin_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.admin_user.email, "password": "InitialStrongPassword!2026"},
            format="json",
        )
        self.assertEqual(admin_login.status_code, status.HTTP_200_OK)
        admin_refresh = admin_login.data["refresh"]

        teacher_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.teacher_user.email, "password": "TeacherStrongPassword!2026"},
            format="json",
        )
        self.assertEqual(teacher_login.status_code, status.HTTP_200_OK)
        teacher_refresh = teacher_login.data["refresh"]

        self._request_and_deliver(self.teacher_user.email)
        _, t_uid, t_token = _extract_uid_token_from_email(mail.outbox[0])

        # Verify confirm query for TEACHER locks User row without LEFT OUTER JOIN on studently_teachers
        with CaptureQueriesContext(connection) as ctx:
            t_confirm = self.client.post(
                "/api/v1/auth/password-reset/confirm/",
                {
                    "uid": t_uid,
                    "token": t_token,
                    "new_password": "TeacherNewlyResetPass!2027",
                    "confirm_password": "TeacherNewlyResetPass!2027",
                },
                format="json",
            )
        self.assertEqual(t_confirm.status_code, status.HTTP_200_OK)
        self.assertEqual(t_confirm.headers.get("Cache-Control"), "no-store")
        # Confirm that the atomic re-fetch query on studently_users does not JOIN studently_teachers
        user_queries_without_join = [
            q["sql"]
            for q in ctx.captured_queries
            if "studently_users" in q["sql"] and "JOIN" not in q["sql"].upper() and q["sql"].upper().startswith("SELECT")
        ]
        self.assertTrue(
            len(user_queries_without_join) >= 1,
            "PasswordResetConfirmView must lock User without joining studently_teachers",
        )

        # Teacher old password fails; new password succeeds
        old_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.teacher_user.email, "password": "TeacherStrongPassword!2026"},
            format="json",
        )
        self.assertEqual(old_login.status_code, status.HTTP_401_UNAUTHORIZED)

        new_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.teacher_user.email, "password": "TeacherNewlyResetPass!2027"},
            format="json",
        )
        self.assertEqual(new_login.status_code, status.HTTP_200_OK)

        # Target user's old refresh token is revoked (401)
        teacher_refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": teacher_refresh},
            format="json",
        )
        self.assertEqual(teacher_refresh_resp.status_code, status.HTTP_401_UNAUTHORIZED)

        # Unrelated user's refresh token remains valid (200)
        admin_refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": admin_refresh},
            format="json",
        )
        self.assertEqual(admin_refresh_resp.status_code, status.HTTP_200_OK)

        # Reusing the same token must be rejected
        reuse_resp = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            {
                "uid": t_uid,
                "token": t_token,
                "new_password": "SecondAttemptStrongPass!2028",
                "confirm_password": "SecondAttemptStrongPass!2028",
            },
            format="json",
        )
        self.assertEqual(reuse_resp.status_code, status.HTTP_400_BAD_REQUEST)

    # 10, 11, 12. Password mismatch, weak passwords, and demo passwords are rejected
    def test_password_mismatch_weak_and_demo_passwords_rejected(self):
        self._request_and_deliver(self.admin_user.email)
        _, uid, token = _extract_uid_token_from_email(mail.outbox[0])

        mismatch = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "StrongPasswordOne!2027",
                "confirm_password": "StrongPasswordTwo!2027",
            },
            format="json",
        )
        self.assertEqual(mismatch.status_code, status.HTTP_400_BAD_REQUEST)

        weak = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "1234567",
                "confirm_password": "1234567",
            },
            format="json",
        )
        self.assertEqual(weak.status_code, status.HTTP_400_BAD_REQUEST)

        demo = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            {
                "uid": uid,
                "token": token,
                "new_password": "alimaama123!",
                "confirm_password": "alimaama123!",
            },
            format="json",
        )
        self.assertEqual(demo.status_code, status.HTTP_400_BAD_REQUEST)

    # 16. Rate limiting works (per-IP, per-email without enumeration, and confirm endpoint)
    def test_rate_limiting_per_email_and_per_ip_and_confirm(self):
        for i in range(3):
            r = self.client.post(
                "/api/v1/auth/password-reset/",
                {"email": "throttle.target@alimaama.org"},
                format="json",
                REMOTE_ADDR=f"10.0.0.{i + 1}",
            )
            self.assertEqual(r.status_code, status.HTTP_200_OK)

        r4 = self.client.post(
            "/api/v1/auth/password-reset/",
            {"email": "throttle.target@alimaama.org"},
            format="json",
            REMOTE_ADDR="10.0.0.99",
        )
        self.assertEqual(r4.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        cache.clear()
        for i in range(5):
            r = self.client.post(
                "/api/v1/auth/password-reset/",
                {"email": f"unique{i}@alimaama.org"},
                format="json",
                REMOTE_ADDR="10.1.1.10",
            )
            self.assertEqual(r.status_code, status.HTTP_200_OK)
        r6 = self.client.post(
            "/api/v1/auth/password-reset/",
            {"email": "unique99@alimaama.org"},
            format="json",
            REMOTE_ADDR="10.1.1.10",
        )
        self.assertEqual(r6.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        cache.clear()
        for _ in range(5):
            r = self.client.post(
                "/api/v1/auth/password-reset/confirm/",
                {
                    "uid": "abc",
                    "token": "bad",
                    "new_password": "ValidPassword!2027",
                    "confirm_password": "ValidPassword!2027",
                },
                format="json",
                REMOTE_ADDR="10.2.2.20",
            )
            self.assertEqual(r.status_code, status.HTTP_400_BAD_REQUEST)
        r_confirm_throttled = self.client.post(
            "/api/v1/auth/password-reset/confirm/",
            {
                "uid": "abc",
                "token": "bad",
                "new_password": "ValidPassword!2027",
                "confirm_password": "ValidPassword!2027",
            },
            format="json",
            REMOTE_ADDR="10.2.2.20",
        )
        self.assertEqual(r_confirm_throttled.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    # 17. Direct-mode email failures do not disclose account existence or SMTP internals
    @override_settings(PASSWORD_RESET_USE_OUTBOX=False)
    def test_direct_email_delivery_failure_returns_generic_200_and_logs_safely(self):
        with patch(
            "apps.accounts.password_reset_outbox.EmailMultiAlternatives.send",
            side_effect=RuntimeError("SMTP AUTH failed: smtp_password=SuperSecretSMTPPass!99"),
        ):
            with self.assertLogs("studently.security", level="ERROR") as captured:
                resp = self.client.post(
                    "/api/v1/auth/password-reset/",
                    {"email": self.admin_user.email},
                    format="json",
                )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertEqual(resp.data["detail"], PasswordResetRequestView.GENERIC_DETAIL)
        joined_logs = "\n".join(captured.output)
        self.assertNotIn("SuperSecretSMTPPass!99", joined_logs)
        self.assertNotIn("#reset-password", joined_logs)

    # 18. Reset URL UID + token + short/whitespace SMTP password log redaction (DEP-15)
    def test_reset_url_uid_token_and_smtp_password_log_redaction(self):
        # Multiple URL forms & parameter orders
        url_cases = [
            "https://portal.alimaama.org/#reset-password?uid=MQ&token=secret-reset-tok-999",
            "https://portal.alimaama.org/#reset-password?token=secret-reset-tok-888&uid=MQ",
            "https://portal.alimaama.org/reset-password?uidb64=MQ==&reset_token=secret-rt-777",
            "https://portal.alimaama.org/reset-password?reset_token=secret-rt-666&uidb64=MQ==",
        ]
        for url in url_cases:
            redacted = redact_sensitive_text(url)
            self.assertNotIn("uid=MQ", redacted)
            self.assertNotIn("uidb64=MQ==", redacted)
            self.assertNotIn("secret-reset-tok", redacted)
            self.assertNotIn("secret-rt-", redacted)
            self.assertNotIn("]]", redacted)

        # Ordinary non-sensitive URL must remain preserved
        normal_url = "https://portal.alimaama.org/api/v1/students/?page=2&search=ali"
        self.assertEqual(redact_sensitive_text(normal_url), normal_url)

        # Short SMTP password (< 8 chars) and whitespace SMTP password must both be redacted
        for smtp_secret in ("s3cr", "  smtp pass  ", "UltraSecretSmtpPassword!9876"):
            with override_settings(EMAIL_HOST_PASSWORD=smtp_secret):
                msg_text = f"SMTP auth error with value {smtp_secret} on relay"
                self.assertNotIn(smtp_secret, redact_sensitive_text(msg_text))

                structured = redact_structured_value(
                    {
                        "email_host_password": smtp_secret,
                        "smtp_password": smtp_secret,
                        "reset_token": "tok-xyz-123",
                        "uidb64": "MQ==",
                        "reset_url": "https://portal.alimaama.org/#reset-password?uid=MQ&token=tok-xyz",
                        "safe_field": "ordinary-non-sensitive-info",
                    }
                )
                self.assertEqual(structured["email_host_password"], "[REDACTED]")
                self.assertEqual(structured["smtp_password"], "[REDACTED]")
                self.assertEqual(structured["reset_token"], "[REDACTED]")
                self.assertEqual(structured["uidb64"], "[REDACTED]")
                self.assertEqual(structured["reset_url"], "[REDACTED]")
                self.assertEqual(structured["safe_field"], "ordinary-non-sensitive-info")

                flt = SensitiveDataFilter()
                rec = logging.LogRecord(
                    name="studently.security",
                    level=logging.ERROR,
                    pathname=__file__,
                    lineno=1,
                    msg="Failure with token=%s and secret=%s",
                    args=("raw-reset-tok-555", smtp_secret),
                    exc_info=None,
                )
                rec.reset_token = "extra-tok-777"
                rec.exc_text = f"Traceback: smtp_password={smtp_secret} url=https://portal.alimaama.org/#reset-password?uid=MQ&token=abc999"
                flt.filter(rec)
                self.assertNotIn(smtp_secret, rec.getMessage())
                self.assertNotIn("raw-reset-tok-555", rec.getMessage())
                self.assertEqual(rec.reset_token, "[REDACTED]")
                self.assertNotIn(smtp_secret, rec.exc_text)
                self.assertNotIn("uid=MQ", rec.exc_text)
                self.assertNotIn("abc999", rec.exc_text)
                self.assertNotIn("]]", rec.exc_text)

    # 19. Unauthenticated users cannot reset passwords via user IDs without valid token
    def test_unauthenticated_cannot_reset_password_via_user_id_endpoint(self):
        resp = self.client.post(
            f"/api/v1/users/{self.admin_user.id}/reset-password/",
            {"newPassword": "UnauthorizedPass!2027"},
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

    # 20. DEFAULT_FROM_EMAIL validation (valid display names, CR/LF, malformed, reserved placeholders)
    def test_default_from_email_validation_rules(self):
        # Valid senders
        for good in (
            "AL-IMAAMA <no-reply@verified-domain.com>",
            "no-reply@alimaama.org",
            "MADARASATUL AL-IMAAM <security@alimaama.org>",
        ):
            ok, reason = validate_sender_email(good, is_production=True)
            self.assertTrue(ok, f"Expected valid sender '{good}', got: {reason}")

        # Invalid senders (CR/LF, malformed, reserved placeholders in production)
        for bad in (
            "",
            "not-an-email",
            "AL-IMAAMA <bad-address>",
            "AL-IMAAMA <no-reply@alimaama.org>\r\nBcc: attacker@evil.org",
            "AL-IMAAMA\nFake <no-reply@alimaama.org>",
            "AL-IMAAMA <no-reply@example.com>",
            "AL-IMAAMA <no-reply@example.org>",
            "AL-IMAAMA <no-reply@example.net>",
            "AL-IMAAMA <no-reply@example.edu>",
            "AL-IMAAMA <no-reply@test.com>",
            "no-reply@mail.example.edu",
            "webmaster@localhost",
            "AL-IMAAMA <no-reply@alimaama.local>",
        ):
            ok, _ = validate_sender_email(bad, is_production=True)
            self.assertFalse(ok, f"Expected invalid production sender '{bad}'")

    # 21. Production configuration safety checks (missing SMTP, placeholder sender, filebased backend)
    def test_production_missing_smtp_placeholder_sender_and_filebased_backend_checks(self):
        with override_settings(
            IS_PRODUCTION=True,
            EMAIL_BACKEND="django.core.mail.backends.filebased.EmailBackend",
            EMAIL_HOST="",
            EMAIL_HOST_USER="",
            EMAIL_HOST_PASSWORD="",
            DEFAULT_FROM_EMAIL="AL-IMAAMA <no-reply@example.edu>",
            FRONTEND_URL="",
        ):
            errors = check_production_email_configuration(None)
            error_ids = {e.id for e in errors}
            self.assertIn("accounts.E001", error_ids)
            self.assertIn("accounts.E002", error_ids)
            self.assertIn("accounts.E005", error_ids)

            with self.assertLogs("studently.security", level="ERROR"):
                resp = self.client.post(
                    "/api/v1/auth/password-reset/",
                    {"email": self.admin_user.email},
                    format="json",
                )
            self.assertEqual(resp.status_code, status.HTTP_200_OK)
            self.assertEqual(PasswordResetOutbox.objects.count(), 0)
            self.assertEqual(len(mail.outbox), 0)

    def test_production_startup_rejects_filebased_backend_tls_ssl_http_frontend_and_bad_sender(self):
        backend_dir = Path(django_settings.BASE_DIR)
        base_prod_env = os.environ.copy()
        base_prod_env.pop("EMAIL_BACKEND", None)
        base_prod_env.update(
            {
                "DJANGO_ENV": "production",
                "DJANGO_DEBUG": "False",
                "DJANGO_ALLOWED_HOSTS": "portal.alimaama.org",
                "DJANGO_SECRET_KEY": "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3x4Y5z6",
                "DB_ENGINE": "sqlite",
                "SQLITE_DB_NAME": ":memory:",
            }
        )

        def _probe(overrides):
            env = base_prod_env.copy()
            env.update(overrides)
            return subprocess.run(
                [
                    sys.executable,
                    "-c",
                    "import os, django; os.environ['DJANGO_SETTINGS_MODULE']='config.settings'; django.setup()",
                ],
                cwd=str(backend_dir),
                env=env,
                capture_output=True,
                text=True,
                timeout=20,
            )

        # File-based backend rejected in production
        res_file = _probe({"EMAIL_BACKEND": "django.core.mail.backends.filebased.EmailBackend"})
        self.assertNotEqual(res_file.returncode, 0)
        self.assertIn("file-based", res_file.stderr)

        # TLS + SSL both enabled rejected
        res_tls = _probe({"EMAIL_USE_TLS": "True", "EMAIL_USE_SSL": "True"})
        self.assertNotEqual(res_tls.returncode, 0)
        self.assertIn("mutually exclusive", res_tls.stderr)

        # HTTP FRONTEND_URL rejected in production
        res_http = _probe({"FRONTEND_URL": "http://portal.alimaama.org"})
        self.assertNotEqual(res_http.returncode, 0)
        self.assertIn("https://", res_http.stderr)

        # Placeholder DEFAULT_FROM_EMAIL rejected in production
        res_placeholder = _probe({"DEFAULT_FROM_EMAIL": "AL-IMAAMA <no-reply@example.edu>"})
        self.assertNotEqual(res_placeholder.returncode, 0)
        self.assertIn("DEFAULT_FROM_EMAIL", res_placeholder.stderr)

    # 22. DEP-17: Stale processing lease recovery, non-stale protection, expiry, max-attempts, and non-blocking enqueue
    @override_settings(PASSWORD_RESET_OUTBOX_LEASE_SECONDS=300)
    def test_stale_processing_recovery_lease_expiry_max_attempts_and_dedup(self):
        now = timezone.now()

        # Case A: Non-stale processing entry must NOT be reclaimed
        fresh_proc = PasswordResetOutbox.objects.create(
            user=self.admin_user,
            status=PasswordResetOutbox.STATUS_PROCESSING,
            attempts=0,
            max_attempts=3,
            next_attempt_at=now - timedelta(seconds=10),
            expires_at=now + timedelta(minutes=25),
        )
        reclaim_fresh = reclaim_stale_processing_entries()
        self.assertEqual(reclaim_fresh, {"reclaimed": 0, "expired": 0, "failed": 0})
        fresh_proc.refresh_from_db()
        self.assertEqual(fresh_proc.status, PasswordResetOutbox.STATUS_PROCESSING)

        # Case B: Make entry stale (updated_at > lease ago) -> reclaimed to pending with backoff, delivered once
        PasswordResetOutbox.objects.filter(pk=fresh_proc.pk).update(
            updated_at=now - timedelta(seconds=360)
        )
        with self.assertLogs("studently.security", level="WARNING"):
            reclaim_stale = reclaim_stale_processing_entries()
        self.assertEqual(reclaim_stale["reclaimed"], 1)
        fresh_proc.refresh_from_db()
        self.assertEqual(fresh_proc.status, PasswordResetOutbox.STATUS_PENDING)
        self.assertEqual(fresh_proc.attempts, 1)
        self.assertEqual(fresh_proc.last_error_code, "WorkerLeaseExpired")
        self.assertGreater(fresh_proc.next_attempt_at, now)

        # Fast-forward next_attempt_at -> delivered once, second pass delivers 0 (no duplicate)
        PasswordResetOutbox.objects.filter(pk=fresh_proc.pk).update(
            next_attempt_at=now - timedelta(seconds=1)
        )
        s1 = process_password_reset_outbox_batch()
        s2 = process_password_reset_outbox_batch()
        self.assertEqual(s1["sent"], 1)
        self.assertEqual(s2["processed"], 0)
        self.assertEqual(len(mail.outbox), 1)

        # Case C: Expired stale processing entry becomes expired and is NOT sent
        expired_stale = PasswordResetOutbox.objects.create(
            user=self.teacher_user,
            status=PasswordResetOutbox.STATUS_PROCESSING,
            attempts=0,
            max_attempts=3,
            next_attempt_at=now - timedelta(minutes=40),
            expires_at=now - timedelta(minutes=5),
        )
        PasswordResetOutbox.objects.filter(pk=expired_stale.pk).update(
            updated_at=now - timedelta(seconds=400)
        )
        with self.assertLogs("studently.security", level="WARNING"):
            s_exp = process_password_reset_outbox_batch()
        self.assertEqual(s_exp["expired"], 1)
        self.assertEqual(s_exp["sent"], 0)
        expired_stale.refresh_from_db()
        self.assertEqual(expired_stale.status, PasswordResetOutbox.STATUS_EXPIRED)

        # Case D: Stale processing entry at max_attempts becomes failed and is NOT retried
        maxed_stale = PasswordResetOutbox.objects.create(
            user=self.teacher_user,
            status=PasswordResetOutbox.STATUS_PROCESSING,
            attempts=2,
            max_attempts=3,
            next_attempt_at=now - timedelta(minutes=10),
            expires_at=now + timedelta(minutes=20),
        )
        PasswordResetOutbox.objects.filter(pk=maxed_stale.pk).update(
            updated_at=now - timedelta(seconds=400)
        )
        with self.assertLogs("studently.security", level="WARNING"):
            s_fail = process_password_reset_outbox_batch()
        self.assertEqual(s_fail["failed"], 1)
        self.assertEqual(s_fail["sent"], 0)
        maxed_stale.refresh_from_db()
        self.assertEqual(maxed_stale.status, PasswordResetOutbox.STATUS_FAILED)
        self.assertEqual(maxed_stale.attempts, 3)

        # Case E: Stale processing row does NOT block a new reset request; older stale row expires cleanly
        stuck = PasswordResetOutbox.objects.create(
            user=self.teacher_user,
            status=PasswordResetOutbox.STATUS_PROCESSING,
            attempts=0,
            max_attempts=3,
            next_attempt_at=now - timedelta(minutes=10),
            expires_at=now + timedelta(minutes=20),
        )
        PasswordResetOutbox.objects.filter(pk=stuck.pk).update(
            created_at=now - timedelta(minutes=10),
            updated_at=now - timedelta(seconds=400),
        )
        newer, created = enqueue_password_reset_email(self.teacher_user)
        self.assertTrue(created)
        self.assertNotEqual(newer.id, stuck.id)
        with self.assertLogs("studently.security", level="WARNING"):
            s_new = process_password_reset_outbox_batch()
        stuck.refresh_from_db()
        newer.refresh_from_db()
        self.assertEqual(stuck.status, PasswordResetOutbox.STATUS_EXPIRED)
        self.assertEqual(newer.status, PasswordResetOutbox.STATUS_SENT)
        self.assertEqual(s_new["sent"], 1)

    # 23. DEP-17: Claim atomicity prevents two workers from claiming the same entry
    def test_second_worker_claim_cannot_claim_already_processing_entry(self):
        enqueue_password_reset_email(self.admin_user)
        first_claim = _claim_due_outbox_entries(batch_size=10)
        second_claim = _claim_due_outbox_entries(batch_size=10)
        self.assertEqual(len(first_claim), 1)
        self.assertEqual(len(second_claim), 0)

    # 24. DEP-17: Worker DB connection resilience (--once failure, transient recovery, bounded error exit)
    def test_worker_command_db_connection_resilience_and_error_bounds(self):
        # --once mode must raise CommandError on OperationalError and call close_old_connections
        with patch(
            "apps.accounts.management.commands.process_password_reset_outbox.close_old_connections"
        ) as mock_close, patch(
            "apps.accounts.management.commands.process_password_reset_outbox.process_password_reset_outbox_batch",
            side_effect=OperationalError("MySQL server has gone away"),
        ):
            with self.assertLogs("studently.security", level="ERROR"):
                with self.assertRaises(CommandError) as ctx:
                    call_command("process_password_reset_outbox", once=True)
        self.assertIn("OperationalError", str(ctx.exception))
        self.assertGreaterEqual(mock_close.call_count, 2)

        # Continuous mode: 1 transient OperationalError -> recovers on next pass -> clean KeyboardInterrupt exit
        call_seq = [
            OperationalError("Lost connection to MySQL server"),
            {"processed": 1, "sent": 1, "retried": 0, "failed": 0, "expired": 0, "reclaimed": 0},
        ]
        sleep_calls = []

        def _fake_sleep(secs):
            sleep_calls.append(secs)
            if len(sleep_calls) >= 2:
                raise KeyboardInterrupt()

        out = StringIO()
        with patch(
            "apps.accounts.management.commands.process_password_reset_outbox.close_old_connections"
        ) as mock_close, patch(
            "apps.accounts.management.commands.process_password_reset_outbox.process_password_reset_outbox_batch",
            side_effect=call_seq,
        ), patch(
            "apps.accounts.management.commands.process_password_reset_outbox.time.sleep",
            side_effect=_fake_sleep,
        ):
            with self.assertLogs("studently.security", level="ERROR"):
                call_command("process_password_reset_outbox", interval=2, max_consecutive_errors=3, stdout=out)
        self.assertIn("sent=1", out.getvalue())
        self.assertIn("worker stopped", out.getvalue())
        self.assertEqual(sleep_calls, [2, 2])
        self.assertGreaterEqual(mock_close.call_count, 4)

        # Continuous mode: persistent DB errors hit max_consecutive_errors and stop cleanly (no infinite loop)
        backoff_sleeps = []
        with patch(
            "apps.accounts.management.commands.process_password_reset_outbox.close_old_connections"
        ), patch(
            "apps.accounts.management.commands.process_password_reset_outbox.process_password_reset_outbox_batch",
            side_effect=OperationalError("Persistent DB outage"),
        ), patch(
            "apps.accounts.management.commands.process_password_reset_outbox.time.sleep",
            side_effect=lambda s: backoff_sleeps.append(s),
        ):
            with self.assertLogs("studently.security", level="ERROR"):
                with self.assertRaises(CommandError) as ctx:
                    call_command("process_password_reset_outbox", interval=2, max_consecutive_errors=3)
        self.assertIn("3 consecutive database errors", str(ctx.exception))
        self.assertEqual(backoff_sleeps, [2, 4])

    # 25. DEP-17: Subprocess isolation holds even when parent process sets EMAIL_BACKEND=locmem
    def test_production_subprocess_isolation_under_parent_locmem_email_backend(self):
        with patch.dict(
            os.environ,
            {"EMAIL_BACKEND": "django.core.mail.backends.locmem.EmailBackend"},
        ):
            self.test_production_startup_rejects_filebased_backend_tls_ssl_http_frontend_and_bad_sender()
