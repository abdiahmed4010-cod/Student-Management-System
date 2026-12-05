"""
DEP-10: JWT Storage, HttpOnly Refresh Cookie, Rotation/Revocation & Missing-Profile Security Tests.

Independently verifies:
- HttpOnly, SameSite=Lax, Path=/api/v1/auth/, Secure (in production) refresh cookies.
- Withholding refresh tokens from JSON responses when browser clients use X-Auth-Transport: cookie.
- Cache-Control: no-store / Pragma: no-cache on auth endpoints.
- Cookie-based refresh CSRF defense-in-depth (X-Requested-With, Origin, Referer, Sec-Fetch-Site).
- Refresh token rotation & blacklisting (old refresh token replay rejected).
- Protected logout revocation (own token revoked, foreign token rejected with 403, malformed token 400).
- Password-change revocation & cookie clearing.
- Fail-closed missing-profile / unprovisioned / invalid-role / deactivated / inconsistent-superuser handling.
- Non-regression of DEP-07 (throttling, log redaction, global auth), DEP-08 (finances), DEP-09 (academic years).
"""

import logging
import os
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.test import TestCase
from rest_framework import exceptions, status
from rest_framework.test import APIClient, APIRequestFactory, force_authenticate
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken

from apps.academics.models import AcademicYear, Teacher
from apps.academics.views import AcademicYearViewSet
from apps.accounts.models import User, UserPermission
from apps.accounts.permissions import IsAuthenticatedActiveUser, IsSuperUser
from apps.accounts.rbac import check_permission, get_user_effective_permissions, provision_user_permissions
from apps.accounts.serializers import (
    StudentlyTokenObtainPairSerializer,
    StudentlyTokenRefreshSerializer,
    _validate_authenticated_user_profile,
)
from apps.accounts.views import CurrentUserView
from apps.core.views import DashboardMetricsView
from apps.examinations.views import ExaminationViewSet
from apps.students.views import StudentViewSet
from config.api_security import SensitiveDataFilter

BACKEND_DIR = Path(__file__).resolve().parents[2]
COOKIE_NAME = getattr(settings, "JWT_REFRESH_COOKIE_NAME", "alimaama_refresh_token")


class DEP10BaseTestCase(TestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.admin_password = "AdminPass!DEP10#2026"
        self.teacher_password = "TeacherPass!DEP10#2026"

        self.superadmin = User.objects.create_superuser(
            email="dep10.super@alimaama.test",
            password=self.admin_password,
            full_name="DEP10 Super Admin",
        )
        provision_user_permissions(self.superadmin, profile_name="full_admin")

        self.teacher_profile = Teacher.objects.create(
            full_name="Ustadh Ibrahim",
            email="dep10.teacher@alimaama.test",
            phone="252611111111",
            specialization="Quran",
            joined_date=date(2025, 1, 1),
            account_status="Active",
        )
        self.teacher_user = User.objects.create_user(
            email="dep10.teacher@alimaama.test",
            password=self.teacher_password,
            full_name="Ustadh Ibrahim",
            role="TEACHER",
            teacher=self.teacher_profile,
        )
        provision_user_permissions(self.teacher_user, profile_name="teacher_default")

        self.academic_year = AcademicYear.objects.filter(is_current=True).first()
        if self.academic_year is None:
            self.academic_year = AcademicYear.objects.create(
                name="2026-2027",
                start_date=date(2026, 9, 1),
                end_date=date(2027, 6, 30),
                status="ACTIVE",
                is_current=True,
            )

    def tearDown(self):
        cache.clear()

    def _cookie_login(self, email, password):
        return self.client.post(
            "/api/v1/auth/token/",
            {"email": email, "password": password},
            format="json",
            HTTP_X_AUTH_TRANSPORT="cookie",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ORIGIN="http://testserver",
        )


class TestDEP10CookieTokenTransport(DEP10BaseTestCase):
    def test_cookie_login_sets_hardened_httponly_cookie_and_omits_refresh_from_json(self):
        resp = self._cookie_login(self.superadmin.email, self.admin_password)
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", resp.data)
        self.assertIn("user", resp.data)
        self.assertNotIn("refresh", resp.data, "Browser cookie transport must not expose refresh token in JSON")
        self.assertNotIn("password", resp.data["user"])

        self.assertEqual(resp["Cache-Control"], "no-store")
        self.assertEqual(resp["Pragma"], "no-cache")

        self.assertIn(COOKIE_NAME, resp.cookies)
        cookie = resp.cookies[COOKIE_NAME]
        self.assertTrue(cookie.value)
        self.assertTrue(cookie["httponly"])
        self.assertEqual(cookie["samesite"], "Lax")
        self.assertEqual(cookie["path"], "/api/v1/auth/")

    def test_production_settings_enforce_secure_httponly_refresh_cookie(self):
        env = os.environ.copy()
        env.update(
            {
                "DJANGO_ENV": "production",
                "DJANGO_DEBUG": "False",
                "DJANGO_SECRET_KEY": "prod-dep10-strong-secret-key-at-least-50-chars-long-99999",
                "DJANGO_ALLOWED_HOSTS": "school.alimaama.edu",
                "CORS_ALLOWED_ORIGINS": "https://school.alimaama.edu",
                "CSRF_TRUSTED_ORIGINS": "https://school.alimaama.edu",
                "DB_ENGINE": "sqlite",
                "SQLITE_DB_NAME": ":memory:",
            }
        )
        env.pop("JWT_REFRESH_COOKIE_SECURE", None)
        env.pop("JWT_REFRESH_COOKIE_SAMESITE", None)
        env.pop("EMAIL_BACKEND", None)

        code = (
            "import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); "
            "django.setup(); from django.conf import settings; "
            "assert settings.JWT_REFRESH_COOKIE_HTTPONLY is True; "
            "assert settings.JWT_REFRESH_COOKIE_SECURE is True; "
            "assert settings.JWT_REFRESH_COOKIE_SAMESITE == 'Lax'; "
            "assert settings.JWT_REFRESH_COOKIE_PATH == '/api/v1/auth/'; "
            "assert settings.CSRF_COOKIE_HTTPONLY is True; "
            "assert settings.SESSION_COOKIE_HTTPONLY is True; "
            "print('PROD_COOKIE_SETTINGS_OK')"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(result.returncode, 0, msg=result.stderr)
        self.assertIn("PROD_COOKIE_SETTINGS_OK", result.stdout)

    def test_samesite_none_without_secure_is_rejected_at_startup(self):
        env = os.environ.copy()
        env.update(
            {
                "DJANGO_ENV": "development",
                "DJANGO_DEBUG": "True",
                "JWT_REFRESH_COOKIE_SAMESITE": "None",
                "JWT_REFRESH_COOKIE_SECURE": "False",
                "DB_ENGINE": "sqlite",
                "SQLITE_DB_NAME": ":memory:",
            }
        )
        code = (
            "import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); "
            "django.setup()"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("ImproperlyConfigured", result.stderr)


class TestDEP10RefreshRotationAndCSRF(DEP10BaseTestCase):
    def test_cookie_refresh_rotates_and_blacklists_old_token(self):
        login_resp = self._cookie_login(self.superadmin.email, self.admin_password)
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
        first_refresh = login_resp.cookies[COOKIE_NAME].value

        refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {},
            format="json",
            HTTP_X_AUTH_TRANSPORT="cookie",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", refresh_resp.data)
        self.assertNotIn("refresh", refresh_resp.data)
        self.assertEqual(refresh_resp["Cache-Control"], "no-store")

        rotated_refresh = refresh_resp.cookies[COOKIE_NAME].value
        self.assertTrue(rotated_refresh)
        self.assertNotEqual(rotated_refresh, first_refresh)

        # Verify rotated access token works on protected endpoint
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {refresh_resp.data['access']}")
        me_resp = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(me_resp.data["email"], self.superadmin.email)

        # Replay of old refresh token via cookie must fail (401) and clear cookie
        replay_client = APIClient()
        replay_client.cookies[COOKIE_NAME] = first_refresh
        replay_resp = replay_client.post(
            "/api/v1/auth/token/refresh/",
            {},
            format="json",
            HTTP_X_AUTH_TRANSPORT="cookie",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(replay_resp.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(replay_resp["Cache-Control"], "no-store")
        self.assertEqual(replay_resp.cookies[COOKIE_NAME].value, "")

    def test_cookie_refresh_rejects_missing_csrf_header_and_untrusted_origin_or_fetch_site(self):
        login_resp = self._cookie_login(self.superadmin.email, self.admin_password)
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)

        # 1. Missing X-Requested-With header
        no_hdr = self.client.post(
            "/api/v1/auth/token/refresh/",
            {},
            format="json",
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(no_hdr.status_code, status.HTTP_403_FORBIDDEN)

        # 2. Untrusted Origin
        bad_origin = self.client.post(
            "/api/v1/auth/token/refresh/",
            {},
            format="json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ORIGIN="https://evil-attacker.example",
        )
        self.assertEqual(bad_origin.status_code, status.HTTP_403_FORBIDDEN)

        # 3. Untrusted Referer
        bad_referer = self.client.post(
            "/api/v1/auth/token/refresh/",
            {},
            format="json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_REFERER="https://evil-attacker.example/csrf.html",
        )
        self.assertEqual(bad_referer.status_code, status.HTTP_403_FORBIDDEN)

        # 4. Cross-site Sec-Fetch-Site
        cross_site = self.client.post(
            "/api/v1/auth/token/refresh/",
            {},
            format="json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ORIGIN="http://testserver",
            HTTP_SEC_FETCH_SITE="cross-site",
        )
        self.assertEqual(cross_site.status_code, status.HTTP_403_FORBIDDEN)

    def test_expired_access_token_and_invalid_refresh_token_rejected(self):
        expired = AccessToken.for_user(self.superadmin)
        expired.set_exp(lifetime=timedelta(seconds=-10))
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {str(expired)}")
        me_resp = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me_resp.status_code, status.HTTP_401_UNAUTHORIZED)

        bad_client = APIClient()
        bad_client.cookies[COOKIE_NAME] = "not-a-valid-jwt-token"
        bad_refresh = bad_client.post(
            "/api/v1/auth/token/refresh/",
            {},
            format="json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(bad_refresh.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(bad_refresh.cookies[COOKIE_NAME].value, "")


class TestDEP10LogoutAndRevocation(DEP10BaseTestCase):
    def test_cookie_logout_blacklists_token_clears_cookie_and_blocks_refresh(self):
        login_resp = self._cookie_login(self.superadmin.email, self.admin_password)
        access = login_resp.data["access"]
        old_refresh = login_resp.cookies[COOKIE_NAME].value

        # Missing CSRF header on cookie logout must fail with 403
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        csrf_fail = self.client.post("/api/v1/auth/logout/", {}, format="json")
        self.assertEqual(csrf_fail.status_code, status.HTTP_403_FORBIDDEN)

        # Valid cookie logout succeeds and clears cookie
        logout_resp = self.client.post(
            "/api/v1/auth/logout/",
            {},
            format="json",
            HTTP_X_AUTH_TRANSPORT="cookie",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(logout_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(logout_resp.data["success"], True)
        self.assertEqual(logout_resp.data["revoked"], True)
        self.assertEqual(logout_resp["Cache-Control"], "no-store")
        self.assertEqual(logout_resp.cookies[COOKIE_NAME].value, "")

        # Reusing revoked refresh token fails with 401
        replay_client = APIClient()
        replay_client.cookies[COOKIE_NAME] = old_refresh
        replay = replay_client.post(
            "/api/v1/auth/token/refresh/",
            {},
            format="json",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(replay.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_logout_rejects_foreign_token_malformed_token_and_unauthenticated_caller(self):
        # Unauthenticated logout -> 401
        anon_resp = self.client.post("/api/v1/auth/logout/", {}, format="json")
        self.assertEqual(anon_resp.status_code, status.HTTP_401_UNAUTHORIZED)

        # Foreign token -> 403 and teacher token remains valid
        teacher_refresh = str(RefreshToken.for_user(self.teacher_user))
        admin_access = str(AccessToken.for_user(self.superadmin))
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {admin_access}")
        foreign_resp = self.client.post(
            "/api/v1/auth/logout/",
            {"refresh": teacher_refresh},
            format="json",
        )
        self.assertEqual(foreign_resp.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(foreign_resp.data["revoked"], False)

        # Teacher refresh token must still work
        still_valid = APIClient().post(
            "/api/v1/auth/token/refresh/",
            {"refresh": teacher_refresh},
            format="json",
        )
        self.assertEqual(still_valid.status_code, status.HTTP_200_OK)

        # Malformed token -> 400 (never silent 200)
        malformed_resp = self.client.post(
            "/api/v1/auth/logout/",
            {"refresh": "corrupted.token.payload"},
            format="json",
        )
        self.assertEqual(malformed_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(malformed_resp.data["revoked"], False)

    def test_password_change_revokes_outstanding_tokens_and_clears_refresh_cookie(self):
        login_resp = self._cookie_login(self.teacher_user.email, self.teacher_password)
        access = login_resp.data["access"]
        old_refresh = login_resp.cookies[COOKIE_NAME].value

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access}")
        change_resp = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "current_password": self.teacher_password,
                "new_password": "NewStrongPass!DEP10#2027",
                "confirm_password": "NewStrongPass!DEP10#2027",
            },
            format="json",
        )
        self.assertEqual(change_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(change_resp["Cache-Control"], "no-store")
        self.assertEqual(change_resp.cookies[COOKIE_NAME].value, "")

        # Old refresh token must be rejected
        retry = APIClient().post(
            "/api/v1/auth/token/refresh/",
            {"refresh": old_refresh},
            format="json",
        )
        self.assertEqual(retry.status_code, status.HTTP_401_UNAUTHORIZED)


class TestDEP10MissingProfileAndInvalidRole(DEP10BaseTestCase):
    def test_unprovisioned_non_superuser_admin_fails_closed_across_modules(self):
        unprovisioned_admin = User.objects.create_user(
            email="dep10.unprov@alimaama.test",
            password=self.admin_password,
            full_name="Unprovisioned Admin",
            role="ADMIN",
        )
        # Ensure zero UserPermission rows exist
        UserPermission.objects.filter(user=unprovisioned_admin).delete()

        login_resp = self._cookie_login(unprovisioned_admin.email, self.admin_password)
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
        perms = login_resp.data["user"]["effective_permissions"]
        for mod_perms in perms.values():
            self.assertFalse(any(mod_perms.values()), "Unprovisioned admin must have all-false permissions")

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_resp.data['access']}")
        for path in [
            "/api/v1/users/",
            "/api/v1/students/",
            "/api/v1/finances/overview/",
            "/api/v1/academic-years/",
        ]:
            resp = self.client.get(path)
            self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN, f"Expected 403 for {path}")

        dash = self.client.get("/api/v1/dashboard/metrics/")
        self.assertEqual(dash.status_code, status.HTTP_200_OK)
        self.assertNotIn("monthlyFeesCollected", dash.data)
        self.assertNotIn("outstandingFees", dash.data)

    def test_unlinked_teacher_never_escalates_to_admin(self):
        unlinked_teacher = User.objects.create_user(
            email="dep10.unlinked@alimaama.test",
            password=self.teacher_password,
            full_name="Unlinked Teacher",
            role="TEACHER",
            teacher=None,
        )
        provision_user_permissions(unlinked_teacher, profile_name="teacher_default")

        login_resp = self._cookie_login(unlinked_teacher.email, self.teacher_password)
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(login_resp.data["user"]["role"], "TEACHER")
        self.assertFalse(login_resp.data["user"]["is_superuser"])

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_resp.data['access']}")
        self.assertEqual(self.client.get("/api/v1/users/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/v1/finances/overview/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.post(
                "/api/v1/academic-years/",
                {"name": "2028-2029", "start_date": "2028-09-01", "end_date": "2029-06-30"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        students_resp = self.client.get("/api/v1/students/")
        self.assertEqual(students_resp.status_code, status.HTTP_200_OK)
        self.assertEqual(students_resp.data.get("count", len(students_resp.data.get("results", []))), 0)

    def test_invalid_or_missing_role_fails_closed_without_db_mutation(self):
        corrupted = User.objects.create_user(
            email="dep10.corrupt@alimaama.test",
            password=self.admin_password,
            full_name="Corrupt Role User",
            role="TEACHER",
        )

        # 1. Database-level CHECK constraint blocks invalid roles from being persisted
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.filter(pk=corrupted.pk).update(role="UNKNOWN")

        # 2. Application-layer fail-closed checks on an in-memory invalid/missing role
        corrupted.role = "UNKNOWN"
        with self.assertRaises(exceptions.AuthenticationFailed):
            _validate_authenticated_user_profile(corrupted)

        self.assertFalse(corrupted.has_perm("accounts.view_user"))
        self.assertFalse(corrupted.has_module_perms("accounts"))
        self.assertFalse(check_permission(corrupted, "students", "view"))
        for mod_perms in get_user_effective_permissions(corrupted).values():
            self.assertFalse(any(mod_perms.values()))

        factory = APIRequestFactory()
        for view_fn, path in [
            (CurrentUserView.as_view(), "/api/v1/auth/me/"),
            (DashboardMetricsView.as_view(), "/api/v1/dashboard/metrics/"),
            (StudentViewSet.as_view({"get": "list"}), "/api/v1/students/"),
            (ExaminationViewSet.as_view({"get": "list"}), "/api/v1/examinations/exams/"),
            (AcademicYearViewSet.as_view({"get": "list"}), "/api/v1/academic-years/"),
        ]:
            req = factory.get(path)
            force_authenticate(req, user=corrupted)
            resp = view_fn(req)
            self.assertEqual(resp.status_code, status.HTTP_403_FORBIDDEN, f"Expected 403 for invalid role on {path}")

        # 3. DB record remains untouched (never mutated to ADMIN)
        corrupted.refresh_from_db()
        self.assertEqual(corrupted.role, "TEACHER")

    def test_deactivated_teacher_profile_and_inactive_user_rejected_on_login_and_refresh(self):
        # Capture tokens while teacher is still active
        login_resp = self._cookie_login(self.teacher_user.email, self.teacher_password)
        teacher_refresh = login_resp.cookies[COOKIE_NAME].value

        # Deactivate linked Teacher profile
        self.teacher_profile.account_status = "Deactivated"
        self.teacher_profile.save(update_fields=["account_status"])

        cache.clear()
        self.assertEqual(
            self._cookie_login(self.teacher_user.email, self.teacher_password).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            APIClient().post("/api/v1/auth/token/refresh/", {"refresh": teacher_refresh}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        # Restore Teacher profile and deactivate User instead
        self.teacher_profile.account_status = "Active"
        self.teacher_profile.save(update_fields=["account_status"])
        self.teacher_user.status = "Deactivated"
        self.teacher_user.is_active = False
        self.teacher_user.save(update_fields=["status", "is_active"])

        cache.clear()
        self.assertEqual(
            self._cookie_login(self.teacher_user.email, self.teacher_password).status_code,
            status.HTTP_401_UNAUTHORIZED,
        )
        self.assertEqual(
            APIClient().post("/api/v1/auth/token/refresh/", {"refresh": teacher_refresh}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

    def test_non_admin_with_forced_superuser_flag_fails_closed(self):
        # 1. Database CHECK constraint blocks non-ADMIN superuser persistence
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.filter(pk=self.teacher_user.pk).update(is_superuser=True)

        # 2. Application-layer fail-closed checks on in-memory inconsistent superuser flag
        self.teacher_user.is_superuser = True
        with self.assertRaises(exceptions.AuthenticationFailed):
            _validate_authenticated_user_profile(self.teacher_user)

        self.assertFalse(self.teacher_user.has_perm("accounts.view_user"))
        self.assertFalse(check_permission(self.teacher_user, "users", "view"))

        factory = APIRequestFactory()
        req = factory.get("/api/v1/auth/me/")
        force_authenticate(req, user=self.teacher_user)
        self.assertEqual(CurrentUserView.as_view()(req).status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(IsSuperUser().has_permission(req, None))
        self.assertFalse(IsAuthenticatedActiveUser().has_permission(req, None))

    def test_invalid_credentials_return_generic_non_enumerating_401(self):
        wrong_pw = self._cookie_login(self.superadmin.email, "WrongPass!123")
        unknown_email = self._cookie_login("nobody@alimaama.test", "WrongPass!123")
        self.assertEqual(wrong_pw.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(unknown_email.status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(wrong_pw.data.get("detail"), unknown_email.data.get("detail"))


class TestDEP10SecurityRegressions(DEP10BaseTestCase):
    def test_sensitive_data_log_filter_redacts_cookies_and_tokens(self):
        log_filter = SensitiveDataFilter()
        record = logging.LogRecord(
            name="studently.api",
            level=logging.WARNING,
            pathname=__file__,
            lineno=1,
            msg="Header cookie=alimaama_refresh_token=eyJhbGciOi.secret.token set-cookie=alimaama_refresh_token=abc123; authorization=Bearer eyJtoken.val",
            args=(),
            exc_info=None,
        )
        log_filter.filter(record)
        self.assertNotIn("eyJhbGciOi", record.msg)
        self.assertNotIn("abc123", record.msg)
        self.assertNotIn("eyJtoken", record.msg)
        self.assertIn("[REDACTED]", record.msg)

    def test_login_endpoint_throttling_preserved(self):
        statuses = []
        for _ in range(6):
            r = self._cookie_login("throttle.probe@alimaama.test", "WrongPass!123")
            statuses.append(r.status_code)
        self.assertEqual(statuses[:5], [status.HTTP_401_UNAUTHORIZED] * 5)
        self.assertEqual(statuses[5], status.HTTP_429_TOO_MANY_REQUESTS)

    def test_dep07_dep08_dep09_boundaries_preserved_with_cookie_auth_tokens(self):
        # Unauthenticated calls still 401
        for path in [
            "/api/v1/auth/me/",
            "/api/v1/dashboard/metrics/",
            "/api/v1/finances/overview/",
            "/api/v1/academic-years/",
        ]:
            self.assertEqual(self.client.get(path).status_code, status.HTTP_401_UNAUTHORIZED)

        # Superadmin cookie login -> access token works for DEP-08 & DEP-09 endpoints
        login_resp = self._cookie_login(self.superadmin.email, self.admin_password)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_resp.data['access']}")
        self.assertEqual(self.client.get("/api/v1/finances/overview/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/academic-years/").status_code, status.HTTP_200_OK)

        # Teacher cookie login -> DEP-08 finance blocked, DEP-09 academic year read allowed / write blocked
        teacher_client = APIClient()
        t_login = teacher_client.post(
            "/api/v1/auth/token/",
            {"email": self.teacher_user.email, "password": self.teacher_password},
            format="json",
            HTTP_X_AUTH_TRANSPORT="cookie",
            HTTP_X_REQUESTED_WITH="XMLHttpRequest",
            HTTP_ORIGIN="http://testserver",
        )
        self.assertEqual(t_login.status_code, status.HTTP_200_OK)
        teacher_client.credentials(HTTP_AUTHORIZATION=f"Bearer {t_login.data['access']}")
        self.assertEqual(teacher_client.get("/api/v1/finances/overview/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(teacher_client.get("/api/v1/academic-years/").status_code, status.HTTP_200_OK)
        self.assertEqual(
            teacher_client.post(
                f"/api/v1/academic-years/{self.academic_year.id}/close/",
                {},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
