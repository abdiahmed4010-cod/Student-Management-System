"""
Phase 2 / DEP-07 — Global API Security Hardening Test Suite.

Independently verifies:
1. DRF DEFAULT_PERMISSION_CLASSES (IsAuthenticatedActiveUser) fail-closed protection
   and explicit public endpoint exceptions (/health/, /auth/token/, /refresh/, /verify/).
2. Inactive/deactivated user rejection across protected endpoints.
3. ADMIN and TEACHER authorization preservation.
4. Global AnonRateThrottle & UserRateThrottle + preservation of auth_token and auth_change_password.
5. Production JSONRenderer-only configuration (BrowsableAPIRenderer disabled in production).
6. Global StudentlyPageNumberPagination metadata, boundaries, page_size cap, and total counts.
7. ExplicitCORSMiddleware allowlist, preflight OPTIONS, unauthorized origin rejection, wildcard block.
8. CSRF middleware enforcement for session-authenticated unsafe requests vs JWT requests.
9. Reverse-proxy HTTPS detection (opt-in), redirect-loop prevention, conservative HSTS, security headers.
10. Sensitive-data log redaction and production 500 error sanitization without tracebacks.
"""

import logging
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.http import HttpResponse
from django.middleware.csrf import CsrfViewMiddleware
from django.middleware.security import SecurityMiddleware
from django.test import RequestFactory, override_settings
from rest_framework import status
from rest_framework.renderers import JSONRenderer
from rest_framework.response import Response
from rest_framework.test import APIClient, APIRequestFactory, APITestCase, force_authenticate
from rest_framework.throttling import AnonRateThrottle, UserRateThrottle
from rest_framework.views import APIView

from apps.academics.models import Classroom, Teacher, TeacherClassAssignment
from apps.accounts.permissions import IsAuthenticatedActiveUser
from apps.accounts.rbac import provision_user_permissions
from apps.students.models import Student
from config.api_security import SensitiveDataFilter, redact_sensitive_text, sanitized_exception_handler
from config.middleware import ExplicitCORSMiddleware

User = get_user_model()


class _BareDefaultPermissionView(APIView):
    """Test view intentionally omitting permission_classes to prove DRF global default."""

    def get(self, request):
        return Response({"ok": True})


class _StrictAnonThrottle(AnonRateThrottle):
    rate = "2/min"


class _StrictUserThrottle(UserRateThrottle):
    rate = "2/min"


class _AnonThrottledProbeView(APIView):
    permission_classes = []
    throttle_classes = [_StrictAnonThrottle]

    def get(self, request):
        return Response({"ok": True})


class _UserThrottledProbeView(APIView):
    permission_classes = [IsAuthenticatedActiveUser]
    throttle_classes = [_StrictUserThrottle]

    def get(self, request):
        return Response({"ok": True})


class _ProductionJsonOnlyView(APIView):
    permission_classes = [IsAuthenticatedActiveUser]
    renderer_classes = [JSONRenderer]

    def get(self, request):
        return Response({"mode": "production-json"})


class _CrashingApiView(APIView):
    permission_classes = [IsAuthenticatedActiveUser]

    def get(self, request):
        raise RuntimeError("Simulated internal database failure with password=SuperSecret123!")


class DEP07GlobalApiSecurityTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_superuser(
            email="admin.dep07@alimaama.test",
            password="AdminDep07Password!2026",
            full_name="DEP07 Admin",
            role="ADMIN",
        )
        self.teacher_profile = Teacher.objects.create(
            full_name="Ustadh DEP07",
            email="teacher.dep07@alimaama.test",
            phone="063-5001122",
            specialization="Quran",
            joined_date=date(2026, 9, 1),
        )
        self.teacher = User.objects.create_user(
            email=self.teacher_profile.email,
            password="TeacherDep07Password!2026",
            full_name=self.teacher_profile.full_name,
            role="TEACHER",
            teacher=self.teacher_profile,
        )
        provision_user_permissions(self.teacher, "teacher_default")

        self.deactivated_user = User.objects.create_user(
            email="inactive.dep07@alimaama.test",
            password="InactiveDep07Password!2026",
            full_name="Inactive Staff",
            role="ADMIN",
            status="Deactivated",
        )

        self.classroom = Classroom.objects.create(
            name="Grade 1 DEP07",
            section="A",
            academic_year="2026-2027",
            teacher=self.teacher_profile,
        )
        TeacherClassAssignment.objects.create(
            teacher=self.teacher_profile,
            classroom=self.classroom,
        )

    def tearDown(self):
        cache.clear()

    # =========================================================================
    # 1. DRF Default Permissions, Public Exceptions & Inactive User Rejection
    # =========================================================================

    def test_default_permission_classes_fail_closed_for_unauthenticated_and_inactive(self):
        """Views omitting permission_classes inherit IsAuthenticatedActiveUser (401/403/200)."""
        self.assertEqual(
            django_settings.REST_FRAMEWORK.get("DEFAULT_PERMISSION_CLASSES"),
            ("apps.accounts.permissions.IsAuthenticatedActiveUser",),
        )

        factory = APIRequestFactory()
        view = _BareDefaultPermissionView.as_view()

        # Unauthenticated -> 401
        req_anon = factory.get("/api/v1/probe/")
        resp_anon = view(req_anon)
        self.assertEqual(resp_anon.status_code, status.HTTP_401_UNAUTHORIZED)

        # Deactivated user -> 403
        req_inactive = factory.get("/api/v1/probe/")
        force_authenticate(req_inactive, user=self.deactivated_user)
        resp_inactive = view(req_inactive)
        self.assertEqual(resp_inactive.status_code, status.HTTP_403_FORBIDDEN)

        # Active user -> 200
        req_ok = factory.get("/api/v1/probe/")
        force_authenticate(req_ok, user=self.admin)
        resp_ok = view(req_ok)
        self.assertEqual(resp_ok.status_code, status.HTTP_200_OK)

    def test_protected_endpoints_reject_unauthenticated_and_inactive_users(self):
        """Protected API endpoints return 401 for anonymous and 403 for deactivated accounts."""
        for endpoint in ("/api/v1/auth/me/", "/api/v1/users/me/", "/api/v1/dashboard/metrics/", "/api/v1/students/"):
            anon_resp = self.client.get(endpoint)
            self.assertEqual(anon_resp.status_code, status.HTTP_401_UNAUTHORIZED, f"Expected 401 on {endpoint}")

        self.client.force_authenticate(user=self.deactivated_user)
        for endpoint in ("/api/v1/auth/me/", "/api/v1/users/me/", "/api/v1/dashboard/metrics/", "/api/v1/students/"):
            inactive_resp = self.client.get(endpoint)
            self.assertEqual(inactive_resp.status_code, status.HTTP_403_FORBIDDEN, f"Expected 403 on {endpoint}")

    def test_public_endpoint_exceptions_remain_accessible(self):
        """Health check and JWT token endpoints remain explicitly public."""
        health = self.client.get("/health/")
        self.assertEqual(health.status_code, status.HTTP_200_OK)

        token_resp = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.admin.email, "password": "AdminDep07Password!2026"},
            format="json",
        )
        self.assertEqual(token_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", token_resp.data)
        self.assertIn("refresh", token_resp.data)

        verify_resp = self.client.post(
            "/api/v1/auth/token/verify/",
            {"token": token_resp.data["access"]},
            format="json",
        )
        self.assertEqual(verify_resp.status_code, status.HTTP_200_OK)

        refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": token_resp.data["refresh"]},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)

    def test_admin_and_teacher_authorization_preserved(self):
        """ADMIN retains full access while TEACHER retains scoped academic access and 403 on finance."""
        self.client.force_authenticate(user=self.admin)
        self.assertEqual(self.client.get("/api/v1/students/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/finances/incomes/").status_code, status.HTTP_200_OK)

        self.client.force_authenticate(user=self.teacher)
        self.assertEqual(self.client.get("/api/v1/students/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/finances/incomes/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/v1/users/").status_code, status.HTTP_403_FORBIDDEN)

    # =========================================================================
    # 2. Global & Endpoint-Specific API Throttling
    # =========================================================================

    def test_global_and_auth_throttle_settings_configured(self):
        """Global AnonRateThrottle/UserRateThrottle and existing auth throttles are all active."""
        drf = django_settings.REST_FRAMEWORK
        self.assertEqual(
            drf.get("DEFAULT_THROTTLE_CLASSES"),
            (
                "rest_framework.throttling.AnonRateThrottle",
                "rest_framework.throttling.UserRateThrottle",
            ),
        )
        rates = drf.get("DEFAULT_THROTTLE_RATES", {})
        self.assertEqual(rates.get("anon"), "60/min")
        self.assertEqual(rates.get("user"), "600/min")
        self.assertEqual(rates.get("auth_token"), "5/min")
        self.assertEqual(rates.get("auth_change_password"), "5/min")

    def test_anonymous_and_authenticated_throttles_return_429(self):
        """AnonRateThrottle and UserRateThrottle enforce 429 once limit is exceeded."""
        factory = APIRequestFactory()

        anon_view = _AnonThrottledProbeView.as_view()
        self.assertEqual(anon_view(factory.get("/api/v1/anon-probe/", REMOTE_ADDR="10.0.0.1")).status_code, 200)
        self.assertEqual(anon_view(factory.get("/api/v1/anon-probe/", REMOTE_ADDR="10.0.0.1")).status_code, 200)
        self.assertEqual(anon_view(factory.get("/api/v1/anon-probe/", REMOTE_ADDR="10.0.0.1")).status_code, 429)

        user_view = _UserThrottledProbeView.as_view()
        for expected in (200, 200, 429):
            req = factory.get("/api/v1/user-probe/")
            force_authenticate(req, user=self.teacher)
            self.assertEqual(user_view(req).status_code, expected)

    def test_existing_login_throttle_preserved(self):
        """POST /api/v1/auth/token/ enforces 5/min and returns 429 on 6th attempt."""
        for _ in range(5):
            resp = self.client.post(
                "/api/v1/auth/token/",
                {"email": self.admin.email, "password": "WrongPassword!999"},
                format="json",
            )
            self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

        throttled = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.admin.email, "password": "WrongPassword!999"},
            format="json",
        )
        self.assertEqual(throttled.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

    # =========================================================================
    # 3. Production Renderer Security
    # =========================================================================

    def test_production_disables_browsable_api_renderer(self):
        """Under DJANGO_ENV=production, ONLY JSONRenderer is enabled (BrowsableAPIRenderer absent)."""
        env = os.environ.copy()
        env.pop("EMAIL_BACKEND", None)
        env.update(
            {
                "DJANGO_ENV": "production",
                "DJANGO_DEBUG": "False",
                "DJANGO_ALLOWED_HOSTS": "portal.example.edu",
                "DJANGO_SECRET_KEY": "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8S9t0U1v2W3x4Y5z6",
                "DB_ENGINE": "sqlite",
                "SQLITE_DB_NAME": ":memory:",
                "CORS_ALLOWED_ORIGINS": "",
                "DJANGO_CSRF_TRUSTED_ORIGINS": "",
                "DJANGO_USE_X_FORWARDED_PROTO": "True",
            }
        )
        backend_dir = Path(django_settings.BASE_DIR)
        probe = (
            "import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings'); "
            "django.setup(); from django.conf import settings; "
            "print('RENDERERS:', ','.join(settings.REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES'])); "
            "print('PROXY_HDR:', settings.SECURE_PROXY_SSL_HEADER); "
            "print('HSTS:', settings.SECURE_HSTS_SECONDS, settings.SECURE_HSTS_INCLUDE_SUBDOMAINS, settings.SECURE_HSTS_PRELOAD); "
            "print('CORS_PROD:', settings.CORS_ALLOWED_ORIGINS); "
            "print('CSRF_PROD:', settings.CSRF_TRUSTED_ORIGINS)"
        )
        result = subprocess.run(
            [sys.executable, "-c", probe],
            cwd=str(backend_dir),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("RENDERERS: rest_framework.renderers.JSONRenderer\n", result.stdout)
        self.assertNotIn("BrowsableAPIRenderer", result.stdout)
        self.assertIn("PROXY_HDR: ('HTTP_X_FORWARDED_PROTO', 'https')", result.stdout)
        self.assertIn("HSTS: 0 False False", result.stdout)
        self.assertIn("CORS_PROD: []", result.stdout)
        self.assertIn("CSRF_PROD: []", result.stdout)

        # Verify JSON-only view never renders HTML Browsable API when Accept: text/html is sent
        factory = APIRequestFactory()
        req = factory.get("/api/v1/json-only/", HTTP_ACCEPT="text/html")
        force_authenticate(req, user=self.admin)
        resp = _ProductionJsonOnlyView.as_view()(req)
        self.assertEqual(resp.status_code, status.HTTP_406_NOT_ACCEPTABLE)

        req_json = factory.get("/api/v1/json-only/", HTTP_ACCEPT="application/json")
        force_authenticate(req_json, user=self.admin)
        resp_json = _ProductionJsonOnlyView.as_view()(req_json)
        self.assertEqual(resp_json.status_code, status.HTTP_200_OK)
        self.assertEqual(resp_json.data, {"mode": "production-json"})

    # =========================================================================
    # 4. Global Pagination Metadata, Boundaries & Clamping
    # =========================================================================

    def test_pagination_metadata_boundaries_and_max_page_size(self):
        """List endpoints return {count, next, previous, results}, honor page/page_size, and handle boundaries."""
        for idx in range(1, 6):
            Student.objects.create(
                admission_number=f"STD-2026-90{idx}",
                full_name=f"Student Page {idx}",
                gender="Male",
                date_of_birth=date(2017, 1, idx),
                parent_phone=f"063-900000{idx}",
                classroom=self.classroom,
                registration_date=date(2026, 9, 1),
            )

        self.client.force_authenticate(user=self.admin)

        page1 = self.client.get("/api/v1/students/?page=1&page_size=2")
        self.assertEqual(page1.status_code, status.HTTP_200_OK)
        self.assertEqual(page1.data["count"], 5)
        self.assertEqual(len(page1.data["results"]), 2)
        self.assertIsNotNone(page1.data["next"])
        self.assertIsNone(page1.data["previous"])

        page2 = self.client.get("/api/v1/students/?page=2&page_size=2")
        self.assertEqual(page2.status_code, status.HTTP_200_OK)
        self.assertEqual(page2.data["count"], 5)
        self.assertEqual(len(page2.data["results"]), 2)
        self.assertIsNotNone(page2.data["next"])
        self.assertIsNotNone(page2.data["previous"])

        page3 = self.client.get("/api/v1/students/?page=3&page_size=2")
        self.assertEqual(page3.status_code, status.HTTP_200_OK)
        self.assertEqual(len(page3.data["results"]), 1)
        self.assertIsNone(page3.data["next"])

        # Out-of-range page returns 404
        out_of_range = self.client.get("/api/v1/students/?page=99&page_size=2")
        self.assertEqual(out_of_range.status_code, status.HTTP_404_NOT_FOUND)

        # Requesting huge page_size is capped by max_page_size (500) without error
        capped = self.client.get("/api/v1/students/?page_size=99999")
        self.assertEqual(capped.status_code, status.HTTP_200_OK)
        self.assertEqual(capped.data["count"], 5)
        self.assertEqual(len(capped.data["results"]), 5)

    # =========================================================================
    # 5. Explicit CORS Security
    # =========================================================================

    @override_settings(
        CORS_ALLOWED_ORIGINS=["https://portal.alimaama.test"],
        CORS_ALLOW_CREDENTIALS=False,
    )
    def test_cors_allows_configured_origin_and_rejects_unauthorized_and_wildcards(self):
        """Configured origin receives explicit ACAO; unauthorized origin gets no ACAO and 403 on preflight."""
        # Allowed origin on normal GET
        ok_get = self.client.get("/health/", HTTP_ORIGIN="https://portal.alimaama.test")
        self.assertEqual(ok_get.status_code, status.HTTP_200_OK)
        self.assertEqual(ok_get.headers.get("Access-Control-Allow-Origin"), "https://portal.alimaama.test")
        self.assertIn("Origin", ok_get.headers.get("Vary", ""))
        self.assertIsNone(ok_get.headers.get("Access-Control-Allow-Credentials"))

        # Allowed origin on preflight OPTIONS
        ok_preflight = self.client.options(
            "/api/v1/students/",
            HTTP_ORIGIN="https://portal.alimaama.test",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        )
        self.assertEqual(ok_preflight.status_code, status.HTTP_200_OK)
        self.assertEqual(ok_preflight.headers.get("Access-Control-Allow-Origin"), "https://portal.alimaama.test")
        self.assertIn("Authorization", ok_preflight.headers.get("Access-Control-Allow-Headers", ""))

        # Unauthorized origin on GET -> NO permissive CORS headers
        bad_get = self.client.get("/health/", HTTP_ORIGIN="https://evil.attacker.invalid")
        self.assertIsNone(bad_get.headers.get("Access-Control-Allow-Origin"))
        self.assertIsNone(bad_get.headers.get("Access-Control-Allow-Credentials"))

        # Unauthorized origin on preflight OPTIONS -> 403 with NO ACAO
        bad_preflight = self.client.options(
            "/api/v1/students/",
            HTTP_ORIGIN="https://evil.attacker.invalid",
            HTTP_ACCESS_CONTROL_REQUEST_METHOD="POST",
        )
        self.assertEqual(bad_preflight.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIsNone(bad_preflight.headers.get("Access-Control-Allow-Origin"))

        # Wildcard '*' injected into settings must NEVER be honored
        with override_settings(CORS_ALLOWED_ORIGINS=["*"]):
            wild_resp = self.client.get("/health/", HTTP_ORIGIN="https://any.attacker.invalid")
            self.assertIsNone(wild_resp.headers.get("Access-Control-Allow-Origin"))

    # =========================================================================
    # 6. CSRF Protection vs JWT Requests
    # =========================================================================

    def test_csrf_enforced_for_session_auth_and_jwt_requests_work(self):
        """CsrfViewMiddleware rejects session-auth unsafe POST without CSRF token, while JWT works."""
        self.assertIn("django.middleware.csrf.CsrfViewMiddleware", django_settings.MIDDLEWARE)

        # Direct Django CsrfViewMiddleware check on session-authenticated unsafe POST without token -> 403
        csrf_middleware = CsrfViewMiddleware(lambda req: HttpResponse("ok"))
        rf = RequestFactory()
        unsafe_req = rf.post("/admin/login/", data={"username": "admin"})
        unsafe_req.user = self.admin
        csrf_result = csrf_middleware.process_view(unsafe_req, lambda r: HttpResponse("ok"), (), {})
        self.assertIsNotNone(csrf_result)
        self.assertEqual(csrf_result.status_code, status.HTTP_403_FORBIDDEN)

        # Session-authenticated unsafe POST WITH matching CSRF cookie & header passes CSRF check
        valid_token = "a" * 32
        valid_req = rf.post(
            "/admin/login/",
            data={"username": "admin"},
            HTTP_X_CSRFTOKEN=valid_token,
        )
        valid_req.COOKIES[django_settings.CSRF_COOKIE_NAME] = valid_token
        valid_req.user = self.admin
        csrf_ok = csrf_middleware.process_view(valid_req, lambda r: HttpResponse("ok"), (), {})
        self.assertIsNone(csrf_ok)

        # JWT-authenticated API request with enforce_csrf_checks=True works cleanly
        token_resp = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.admin.email, "password": "AdminDep07Password!2026"},
            format="json",
        )
        self.assertEqual(token_resp.status_code, status.HTTP_200_OK)
        csrf_client = APIClient(enforce_csrf_checks=True)
        csrf_client.credentials(HTTP_AUTHORIZATION=f"Bearer {token_resp.data['access']}")
        me_resp = csrf_client.get("/api/v1/auth/me/")
        self.assertEqual(me_resp.status_code, status.HTTP_200_OK)

    # =========================================================================
    # 7. Reverse Proxy HTTPS Detection & Security Headers
    # =========================================================================

    def test_security_headers_and_reverse_proxy_https_detection(self):
        """Security headers are active and SECURE_PROXY_SSL_HEADER prevents redirect loops only when enabled."""
        self.assertEqual(django_settings.X_FRAME_OPTIONS, "DENY")
        self.assertTrue(django_settings.SECURE_CONTENT_TYPE_NOSNIFF)
        self.assertEqual(django_settings.SECURE_REFERRER_POLICY, "same-origin")
        self.assertTrue(django_settings.SESSION_COOKIE_HTTPONLY)
        self.assertTrue(django_settings.CSRF_COOKIE_HTTPONLY)
        self.assertEqual(django_settings.SESSION_COOKIE_SAMESITE, "Lax")
        self.assertEqual(django_settings.CSRF_COOKIE_SAMESITE, "Lax")

        # Default dev configuration does NOT trust arbitrary X-Forwarded-Proto
        self.assertIsNone(django_settings.SECURE_PROXY_SSL_HEADER)

        # Check live response headers
        resp = self.client.get("/health/")
        self.assertEqual(resp.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(resp.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(resp.headers.get("Referrer-Policy"), "same-origin")

        # When SECURE_SSL_REDIRECT=True and SECURE_PROXY_SSL_HEADER is configured:
        # plain HTTP redirects (301), while trusted proxy HTTPS header serves 200 (no redirect loop)
        with override_settings(
            SECURE_SSL_REDIRECT=True,
            SECURE_PROXY_SSL_HEADER=("HTTP_X_FORWARDED_PROTO", "https"),
        ):
            sec_mw = SecurityMiddleware(lambda req: HttpResponse("ok"))
            rf = RequestFactory()

            http_resp = sec_mw(rf.get("/health/"))
            self.assertEqual(http_resp.status_code, status.HTTP_301_MOVED_PERMANENTLY)

            https_proxy_resp = sec_mw(rf.get("/health/", HTTP_X_FORWARDED_PROTO="https"))
            self.assertEqual(https_proxy_resp.status_code, status.HTTP_200_OK)

    # =========================================================================
    # 8. Sensitive Data Redaction & Production Error Sanitization
    # =========================================================================

    def test_sensitive_logging_filter_and_production_error_sanitization(self):
        """SensitiveDataFilter redacts secrets/tokens, and DEBUG=False returns sanitized JSON 500."""
        raw = (
            'Auth failed Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig '
            'password="MyPassword!123" refresh="ref_token_xyz" secret_key=TopSecretValue'
        )
        redacted = redact_sensitive_text(raw)
        self.assertNotIn("eyJhbGciOiJIUzI1NiJ9", redacted)
        self.assertNotIn("MyPassword!123", redacted)
        self.assertNotIn("ref_token_xyz", redacted)
        self.assertNotIn("TopSecretValue", redacted)
        self.assertIn("[REDACTED]", redacted)

        # Verify logging.Filter mutates LogRecord safely
        log_filter = SensitiveDataFilter()
        record = logging.LogRecord(
            name="studently.api",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Header Bearer secret.jwt.token failed with password=%s",
            args=("PlaintextPass!99",),
            exc_info=None,
        )
        self.assertTrue(log_filter.filter(record))
        self.assertNotIn("secret.jwt.token", record.getMessage())
        self.assertNotIn("PlaintextPass!99", record.getMessage())

        # Verify production unhandled exception returns sanitized 500 without traceback or secret
        with override_settings(DEBUG=False):
            fake_req = SimpleNamespace(method="GET", path="/api/v1/crash/")
            with self.assertLogs("studently.api", level="ERROR") as captured:
                resp = sanitized_exception_handler(
                    RuntimeError("Internal failure with password=LeakMeNot"),
                    {"request": fake_req, "view": _CrashingApiView()},
                )
            self.assertIsNotNone(resp)
            self.assertEqual(resp.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
            self.assertEqual(resp.data, {"detail": "An unexpected server error occurred."})
            self.assertNotIn("LeakMeNot", str(resp.data))
            self.assertNotIn("Traceback", str(resp.data))
            # Log contains diagnostic view/method/path/exception class, NOT exception message body
            self.assertTrue(any("RuntimeError" in line and "_CrashingApiView" in line for line in captured.output))
            self.assertFalse(any("LeakMeNot" in line for line in captured.output))
