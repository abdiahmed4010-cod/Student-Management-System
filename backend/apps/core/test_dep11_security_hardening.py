"""
DEP-11 Security Hardening Automated Test Matrix:
- Structured logging sensitive-data redaction, nested args/extra, rotation & non-public paths.
- Media upload extension/MIME/content validation, double-extension/traversal/size/empty checks,
  HTML/SVG blocking, collision prevention, source overwrite protection, and private RBAC serving.
- Backup integrity, permission & public-dir restrictions, temp cleanup, invalid archive rejection,
  MySQL CLI credential safety, and isolated SQLite fixture restore (non-MySQL).
- Django Admin access control, model-level RBAC, token/PII redaction, financial immutability,
  Academic Year lifecycle protection, and configurable DJANGO_ADMIN_URL.
"""

from datetime import date
from decimal import Decimal
from io import BytesIO
import json
import logging
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
from unittest import mock
import zipfile

from django.conf import settings
from django.contrib import admin
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, RequestFactory, TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient, APIRequestFactory
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from apps.academics.models import AcademicYear, Classroom
from apps.accounts.models import User, UserPermission
from apps.accounts.rbac import provision_user_permissions
from apps.core.serializers import SystemSettingSerializer
from apps.finances.models import FeeStructure, InvoiceItem, StudentInvoice, StudentPayment
from apps.students.models import Student
from config.api_security import (
    SafeStructuredFormatter,
    SensitiveDataFilter,
    redact_sensitive_text,
    sanitized_exception_handler,
)
from config.backup_security import (
    BackupSecurityError,
    backup_sqlite_fixture_database,
    build_mysql_dump_plan,
    create_verified_backup_archive,
    restore_sqlite_fixture_database,
    temporary_mysql_defaults_file,
    validate_backup_destination,
    verify_backup_archive,
)
from config.media_security import validate_uploaded_file

BACKEND_DIR = Path(__file__).resolve().parents[2]
SAMPLE_PNG = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
SAMPLE_PDF = b"%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\ntrailer << >>\n%%EOF\n"


def _make_sample_xlsx_bytes() -> bytes:
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types></Types>")
        zf.writestr("xl/workbook.xml", "<workbook></workbook>")
    return buf.getvalue()


class _CrashingApiView(APIView):
    def get(self, request):
        raise RuntimeError("Simulated DB crash mysql://root:TopSecretDbPass!@127.0.0.1/alimaama")


# =============================================================================
# 1. LOGGING SECURITY & ROTATION TESTS
# =============================================================================


class TestDEP11LoggingSecurity(TestCase):
    def test_redacts_passwords_tokens_cookies_secret_key_db_credentials_and_nested_data(self):
        flt = SensitiveDataFilter()
        fake_jwt = "eyJhbGciOiJIUzI1NiJ9.eyJ1c2VyX2lkIjoiMTIzIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        raw_secret = settings.SECRET_KEY

        record = logging.LogRecord(
            name="studently.api",
            level=logging.WARNING,
            pathname=__file__,
            lineno=1,
            msg=(
                "Auth failure user_id=%s payload=%s uri=mysql://admin:DbSecret99@db.local:3306/prod "
                "Authorization: Bearer %s Cookie: alimaama_refresh_token=RefreshCookieVal123 "
                "Set-Cookie: sessionid=SessVal999 raw_key=%s"
            ),
            args=(
                "usr-safe-42",
                {
                    "password": "PlainPassword!1",
                    "nested": {
                        "newPassword": "ChangedPass!2",
                        "refresh_token": "RefTokSecret777",
                        "access_token": fake_jwt,
                        "safe_module": "students",
                    },
                },
                fake_jwt,
                raw_secret,
            ),
            exc_info=None,
        )
        record.extra_ctx = {
            "current_password": "HiddenCurrentPass",
            "database_url": "mysql://svc:HiddenUriPass@10.0.0.5/school",
            "action": "view",
        }

        flt.filter(record)
        formatter = SafeStructuredFormatter(fmt_mode="json")
        output = formatter.format(record)
        parsed = json.loads(output)

        # Sensitive values must never survive
        for secret in (
            "PlainPassword!1",
            "ChangedPass!2",
            "RefTokSecret777",
            fake_jwt,
            "DbSecret99",
            "RefreshCookieVal123",
            "SessVal999",
            raw_secret,
            "HiddenCurrentPass",
            "HiddenUriPass",
        ):
            self.assertNotIn(secret, output, f"Secret leaked into log output: {secret}")

        # Ordinary diagnostic information must remain intact
        self.assertIn("usr-safe-42", parsed["message"])
        self.assertIn("students", parsed["message"])
        self.assertEqual(parsed["extra"]["extra_ctx"]["action"], "view")
        self.assertEqual(parsed["extra"]["extra_ctx"]["current_password"], "[REDACTED]")

    @override_settings(DEBUG=False)
    def test_production_exception_handler_hides_tracebacks_and_secrets(self):
        rf = APIRequestFactory()
        req = rf.get("/api/v1/crash-probe/")
        exc = RuntimeError("Crash mysql://root:LeakPass123@127.0.0.1/db")
        resp = sanitized_exception_handler(exc, {"request": req, "view": _CrashingApiView()})
        self.assertEqual(resp.status_code, status.HTTP_500_INTERNAL_SERVER_ERROR)
        self.assertEqual(resp.data, {"detail": "An unexpected server error occurred."})
        self.assertNotIn("Traceback", str(resp.data))
        self.assertNotIn("LeakPass123", str(resp.data))

    def test_logging_rotation_and_non_public_log_dir_enforcement(self):
        with tempfile.TemporaryDirectory() as tmp_log_dir:
            env = os.environ.copy()
            env.pop("EMAIL_BACKEND", None)
            env.update(
                {
                    "DJANGO_ENV": "production",
                    "DJANGO_DEBUG": "False",
                    "DJANGO_SECRET_KEY": "prod-dep11-strong-secret-key-at-least-50-chars-long-88888",
                    "DJANGO_ALLOWED_HOSTS": "school.alimaama.edu",
                    "DJANGO_LOG_TO_FILE": "True",
                    "DJANGO_LOG_DIR": tmp_log_dir,
                    "DJANGO_LOG_MAX_BYTES": "2097152",
                    "DJANGO_LOG_BACKUP_COUNT": "5",
                    "DB_ENGINE": "sqlite",
                    "SQLITE_DB_NAME": ":memory:",
                }
            )
            code = (
                "import os, django; os.environ['DJANGO_SETTINGS_MODULE']='config.settings'; django.setup(); "
                "from django.conf import settings; "
                "h = settings.LOGGING['handlers']['rotating_file']; "
                "assert h['maxBytes'] == 2097152; "
                "assert h['backupCount'] == 5; "
                "assert 'redact_sensitive' in h['filters']; "
                "assert all(not cfg.get('propagate', True) for cfg in settings.LOGGING['loggers'].values()); "
                "print('ROTATION_OK')"
            )
            res = subprocess.run([sys.executable, "-c", code], cwd=str(BACKEND_DIR), env=env, capture_output=True, text=True, timeout=30)
            self.assertEqual(res.returncode, 0, msg=res.stderr)
            self.assertIn("ROTATION_OK", res.stdout)

        # Log dir pointing into public/dist must fail fast with ImproperlyConfigured
        bad_env = os.environ.copy()
        bad_env.update(
            {
                "DJANGO_LOG_DIR": str((BACKEND_DIR.parent / "dist").resolve()),
                "DB_ENGINE": "sqlite",
                "SQLITE_DB_NAME": ":memory:",
            }
        )
        bad_res = subprocess.run(
            [sys.executable, "-c", "import os, django; os.environ['DJANGO_SETTINGS_MODULE']='config.settings'; django.setup()"],
            cwd=str(BACKEND_DIR),
            env=bad_env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertNotEqual(bad_res.returncode, 0)
        self.assertIn("ImproperlyConfigured", bad_res.stderr)


# =============================================================================
# 2. MEDIA UPLOAD & SERVING SECURITY TESTS
# =============================================================================


class TestDEP11MediaSecurity(TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.media_root = Path(self.tmp_dir.name) / "media"
        self.private_root = Path(self.tmp_dir.name) / "private_media"
        self.media_root.mkdir()
        self.private_root.mkdir()

        self.admin = User.objects.create_superuser(
            email="dep11.media.admin@alimaama.test",
            password="AdminPass!DEP11#2026",
            full_name="Media Admin",
        )
        provision_user_permissions(self.admin, profile_name="full_admin")

        self.unprovisioned_admin = User.objects.create_user(
            email="dep11.media.unprov@alimaama.test",
            password="AdminPass!DEP11#2026",
            full_name="No Perms Admin",
            role="ADMIN",
        )
        UserPermission.objects.filter(user=self.unprovisioned_admin).delete()

        self.teacher = User.objects.create_user(
            email="dep11.media.teacher@alimaama.test",
            password="TeacherPass!DEP11#2026",
            full_name="Media Teacher",
            role="TEACHER",
        )
        provision_user_permissions(self.teacher, profile_name="teacher_default")

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_valid_image_document_uploads_collision_handling_and_private_serving(self):
        with override_settings(
            MEDIA_ROOT=self.media_root,
            PRIVATE_MEDIA_ROOT=self.private_root,
            MEDIA_MAX_UPLOAD_BYTES=1024 * 1024,
        ):
            client = APIClient()
            client.force_authenticate(user=self.admin)

            # 1. Valid PNG upload to public_media
            img = SimpleUploadedFile("crest.png", SAMPLE_PNG, content_type="image/png")
            r_img = client.post("/api/v1/media/documents/", {"category": "public_media", "file": img}, format="multipart")
            self.assertEqual(r_img.status_code, status.HTTP_201_CREATED)
            self.assertEqual(r_img.data["classification"], "PUBLIC")
            self.assertEqual(r_img.data["content_type"], "image/png")

            # 2. Valid PDF & XLSX uploads to private_documents
            pdf1 = SimpleUploadedFile("transcript.pdf", SAMPLE_PDF, content_type="application/pdf")
            pdf2 = SimpleUploadedFile("transcript.pdf", SAMPLE_PDF + b"% second", content_type="application/pdf")
            xlsx = SimpleUploadedFile(
                "roster.xlsx",
                _make_sample_xlsx_bytes(),
                content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            r_pdf1 = client.post("/api/v1/media/documents/", {"category": "private_documents", "file": pdf1}, format="multipart")
            r_pdf2 = client.post("/api/v1/media/documents/", {"category": "private_documents", "file": pdf2}, format="multipart")
            r_xlsx = client.post("/api/v1/media/documents/", {"category": "private_documents", "file": xlsx}, format="multipart")

            self.assertEqual(r_pdf1.status_code, status.HTTP_201_CREATED)
            self.assertEqual(r_pdf2.status_code, status.HTTP_201_CREATED)
            self.assertEqual(r_xlsx.status_code, status.HTTP_201_CREATED)

            # Filename collision produces unique stored names; first file is never overwritten
            fn1 = r_pdf1.data["filename"]
            fn2 = r_pdf2.data["filename"]
            self.assertNotEqual(fn1, fn2)
            self.assertTrue((self.private_root / "private_documents" / fn1).is_file())
            self.assertTrue((self.private_root / "private_documents" / fn2).is_file())

            # 3. Private document authorization checks
            dl_url = f"/api/v1/media/documents/private_documents/{fn1}/"
            self.assertEqual(APIClient().get(dl_url).status_code, status.HTTP_401_UNAUTHORIZED)

            t_client = APIClient()
            t_client.force_authenticate(user=self.teacher)
            self.assertEqual(t_client.get(dl_url).status_code, status.HTTP_403_FORBIDDEN)

            u_client = APIClient()
            u_client.force_authenticate(user=self.unprovisioned_admin)
            self.assertEqual(u_client.get(dl_url).status_code, status.HTTP_403_FORBIDDEN)

            # Authorized admin receives file with nosniff, private no-store, CSP sandbox & attachment disposition
            ok_dl = client.get(dl_url)
            self.assertEqual(ok_dl.status_code, status.HTTP_200_OK)
            self.assertEqual(ok_dl["X-Content-Type-Options"], "nosniff")
            self.assertEqual(ok_dl["Cache-Control"], "private, no-store")
            self.assertIn("sandbox", ok_dl["Content-Security-Policy"])
            self.assertTrue(ok_dl["Content-Disposition"].startswith("attachment;"))
            ok_dl.close()

    def test_malicious_uploads_rejected_for_extension_mime_double_ext_traversal_size_empty_html_svg(self):
        with override_settings(
            MEDIA_ROOT=self.media_root,
            PRIVATE_MEDIA_ROOT=self.private_root,
            MEDIA_MAX_UPLOAD_BYTES=1024,
        ):
            client = APIClient()
            client.force_authenticate(user=self.admin)

            bad_cases = [
                ("disallowed_exe", SimpleUploadedFile("run.exe", b"MZ\x90\x00test", content_type="application/octet-stream")),
                ("disallowed_php", SimpleUploadedFile("shell.php", b"<?php echo 1; ?>", content_type="text/plain")),
                ("disallowed_svg", SimpleUploadedFile("icon.svg", b"<svg onload=alert(1)></svg>", content_type="image/svg+xml")),
                ("disallowed_html", SimpleUploadedFile("page.html", b"<html><script>alert(1)</script></html>", content_type="text/html")),
                ("mime_content_mismatch_html_as_png", SimpleUploadedFile("fake.png", b"<!doctype html><script>x</script>", content_type="image/png")),
                ("mime_header_mismatch", SimpleUploadedFile("real.png", SAMPLE_PNG, content_type="text/html")),
                ("double_ext_php_png", SimpleUploadedFile("avatar.php.png", SAMPLE_PNG, content_type="image/png")),
                ("double_ext_svg_pdf", SimpleUploadedFile("cert.svg.pdf", SAMPLE_PDF, content_type="application/pdf")),
                ("active_html_inside_txt", SimpleUploadedFile("note.txt", b"<html><script>alert(1)</script></html>", content_type="text/plain")),
                ("empty_file", SimpleUploadedFile("empty.pdf", b"", content_type="application/pdf")),
                ("oversized_file", SimpleUploadedFile("huge.pdf", SAMPLE_PDF + (b"A" * 2048), content_type="application/pdf")),
            ]

            for label, fobj in bad_cases:
                resp = client.post(
                    "/api/v1/media/documents/",
                    {"category": "attachments", "file": fobj},
                    format="multipart",
                )
                self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST, f"Case '{label}' should be rejected")

            # Path traversal filename validation directly (SimpleUploadedFile strips dirs, so test validator directly)
            class _RawUpload:
                def __init__(self, name, data):
                    self.name = name
                    self.size = len(data)
                    self.content_type = "image/png"
                    self._buf = BytesIO(data)
                def read(self, n=-1):
                    return self._buf.read(n)
                def seek(self, pos):
                    self._buf.seek(pos)

            for bad_name in ("../../config/settings.py", "..\\..\\evil.png", "/etc/passwd.png", "bad\x00.png"):
                with self.assertRaises(ValidationError, msg=f"Traversal '{bad_name}' must fail"):
                    validate_uploaded_file(_RawUpload(bad_name, SAMPLE_PNG), category="private_documents")

            # SystemSettingSerializer rejects unsafe institution_logo paths
            for unsafe_logo in (
                "/assets/../../backend/config/settings.py",
                "javascript:alert(1)",
                "data:image/svg+xml,<svg/>",
                "/media/evil.svg",
                "/media/page.html",
            ):
                s = SystemSettingSerializer(data={"institution_logo": unsafe_logo}, partial=True)
                self.assertFalse(s.is_valid(), f"Unsafe institution_logo '{unsafe_logo}' must be rejected")

    def test_institution_logo_percent_encoded_traversal_and_valid_references(self):
        # Patch A: Reject percent-encoded, double-encoded, mixed-case, backslash, double-extension, empty & malformed logos
        rejected_logos = [
            "/media/%2e%2e/config/settings.py.png",
            "/media/%2E%2e/config/settings.png",
            "/media/%252e%252e/config/settings.png",
            "/media/%252e%252e%252fconfig/settings.png",
            "/media/%5c..%5csettings.png",
            "/media/%5Csecret.png",
            "/assets/%2e%2E%2Fsecret.jpg",
            "/media/logo%00.png",
            "/media/shell.php.png",
            "/assets/evil.svg.jpg",
            "https://cdn.alimaama.edu/x.html.png",
            "https://cdn.alimaama.edu/%2e%2e/secret.png",
            "https://user:pass@cdn.alimaama.edu/logo.png",
            "http://cdn.alimaama.edu/logo.png",
            "",
            "   ",
            "/media/logo.png?x=1",
            "/media/logo.png#frag",
            "relative/logo.png",
        ]
        for bad in rejected_logos:
            ser = SystemSettingSerializer(data={"institution_logo": bad}, partial=True)
            self.assertFalse(ser.is_valid(), f"Expected logo '{bad}' to be rejected")

        # Preserve legitimate institutional PNG/JPEG/WebP references
        valid_logos = [
            "/assets/aistudio/image_6159b039.png",
            "/media/public_media/school_crest.jpg",
            "/media/public_media/badge.jpeg",
            "/media/public_media/emblem.webp",
            "https://cdn.alimaama.edu/logos/crest.png",
            "https://cdn.alimaama.edu/logos/banner.webp",
        ]
        for good in valid_logos:
            ser = SystemSettingSerializer(data={"institution_logo": good}, partial=True)
            self.assertTrue(ser.is_valid(), f"Expected valid logo '{good}' to pass: {ser.errors}")

    def test_media_root_cannot_target_application_source_directories(self):
        env = os.environ.copy()
        env.update(
            {
                "DJANGO_MEDIA_ROOT": str((BACKEND_DIR / "apps").resolve()),
                "DB_ENGINE": "sqlite",
                "SQLITE_DB_NAME": ":memory:",
            }
        )
        res = subprocess.run(
            [sys.executable, "-c", "import os, django; os.environ['DJANGO_SETTINGS_MODULE']='config.settings'; django.setup()"],
            cwd=str(BACKEND_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("ImproperlyConfigured", res.stderr)


# =============================================================================
# 3. BACKUP INTEGRITY, PERMISSIONS, CLEANUP & ISOLATED FIXTURE RESTORE TESTS
# =============================================================================


class TestDEP11BackupSecurity(TestCase):
    def test_backup_integrity_temp_cleanup_invalid_rejection_and_isolated_sqlite_fixture_restore(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            src_db = tmp_path / "fixture_source.sqlite3"
            backup_dir = tmp_path / "secure_backups"
            restored_db = tmp_path / "fixture_restored.sqlite3"

            # Create isolated fixture database (never touches backend/db.sqlite3)
            conn = sqlite3.connect(str(src_db))
            try:
                conn.execute("CREATE TABLE fixture_students (id INTEGER PRIMARY KEY, code TEXT NOT NULL, balance REAL NOT NULL)")
                conn.execute("INSERT INTO fixture_students (code, balance) VALUES ('STD-TEST-001', 45.50)")
                conn.commit()
            finally:
                conn.close()

            # 1. Backup fixture & verify integrity
            res = backup_sqlite_fixture_database(src_db, backup_dir, "fixture_daily_01")
            self.assertTrue(res.success, msg=res.error)
            self.assertIsNotNone(res.archive_path)
            self.assertIsNotNone(res.manifest_path)

            ok, msg = verify_backup_archive(res.archive_path, res.manifest_path)
            self.assertTrue(ok, msg=msg)

            # Verify no leftover temp files in backup directory
            leftovers = [p.name for p in backup_dir.iterdir() if p.name.endswith(".tmp") or p.name.startswith(".")]
            self.assertEqual(leftovers, [])

            # 2. Restore into isolated target database and verify schema + records
            restored_ok, restored_msg = restore_sqlite_fixture_database(res.archive_path, restored_db, res.manifest_path)
            self.assertTrue(restored_ok, msg=restored_msg)

            rconn = sqlite3.connect(str(restored_db))
            try:
                row = rconn.execute("SELECT code, balance FROM fixture_students").fetchone()
                self.assertEqual(row, ("STD-TEST-001", 45.50))
            finally:
                rconn.close()

            # 3. Tampered archive must be rejected cleanly
            arc = Path(res.archive_path)
            tampered = tmp_path / "tampered.sql.gz"
            tampered.write_bytes(arc.read_bytes() + b"corrupt")
            tampered_ok, tampered_msg = verify_backup_archive(tampered, res.manifest_path)
            self.assertFalse(tampered_ok)
            self.assertIn("SHA-256", tampered_msg)

            # 4. Empty payload returns safe failure diagnostic
            empty_res = create_verified_backup_archive(b"", backup_dir, "empty_test")
            self.assertFalse(empty_res.success)
            self.assertTrue(empty_res.error)

            # 5. Refuses to touch repository backend/db.sqlite3
            with self.assertRaises(BackupSecurityError):
                backup_sqlite_fixture_database(BACKEND_DIR / "db.sqlite3", backup_dir, "forbidden")

    def test_backup_destination_blocks_public_dirs_and_mysql_plan_omits_password_from_argv(self):
        for forbidden in (
            BACKEND_DIR.parent / "dist",
            BACKEND_DIR.parent / "assets",
            Path(settings.STATIC_ROOT),
            Path(settings.MEDIA_ROOT),
            BACKEND_DIR / "apps",
        ):
            with self.assertRaises(BackupSecurityError):
                validate_backup_destination(forbidden)

        cmd = build_mysql_dump_plan(
            db_name="alimaama_prod",
            db_host="127.0.0.1",
            db_port=3306,
            defaults_extra_file="/tmp/.mysql_opts_0600.cnf",
            schema_only=False,
        )
        joined = " ".join(cmd)
        self.assertIn("--defaults-extra-file=", joined)
        self.assertIn("--single-transaction", joined)
        self.assertNotIn("--password", joined)
        self.assertNotIn("-p", cmd)

        # Verify no public backup URL exists
        self.assertEqual(Client().get("/backups/").status_code, status.HTTP_404_NOT_FOUND)

    def test_temporary_mysql_defaults_file_permissions_cleanup_and_archive_rollback(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            secret_pw = 'My$ecret"Pass\\2026'

            # 1. Successful temporary credential creation, escaping, and normal cleanup
            captured_path = None
            with temporary_mysql_defaults_file(
                user="backup_svc",
                password=secret_pw,
                host="127.0.0.1",
                port=3306,
                temp_dir=tmp_path,
            ) as cnf_path:
                captured_path = cnf_path
                self.assertTrue(cnf_path.is_file())
                content = cnf_path.read_text(encoding="utf-8")
                self.assertIn("[client]", content)
                self.assertIn('user="backup_svc"', content)
                self.assertIn(r'password="My$ecret\"Pass\\2026"', content)

                # Plan built with defaults file must never leak password into argv
                cmd = build_mysql_dump_plan(
                    db_name="alimaama_prod",
                    db_host="127.0.0.1",
                    db_port=3306,
                    defaults_extra_file=cnf_path,
                )
                self.assertNotIn(secret_pw, " ".join(cmd))
                self.assertIn(f"--defaults-extra-file={cnf_path}", cmd)

            # File must be unconditionally removed after normal exit
            self.assertFalse(captured_path.exists())

            # 2. Cleanup after exception inside context manager
            err_path = None
            with self.assertRaises(RuntimeError):
                with temporary_mysql_defaults_file(
                    user="backup_svc",
                    password="TempSecret!Exception",
                    temp_dir=tmp_path,
                ) as cnf_path:
                    err_path = cnf_path
                    self.assertTrue(cnf_path.is_file())
                    raise RuntimeError("Simulated dump error")
            self.assertFalse(err_path.exists())

            # 3. Environment-based loading + restrictive 0600 chmod call on POSIX path
            with mock.patch.dict(
                os.environ,
                {"DB_USER": "env_user", "DB_PASSWORD": "EnvSecret!Pass99", "DB_HOST": "127.0.0.1", "DB_PORT": "3306"},
            ):
                with mock.patch("config.backup_security._is_posix", return_value=True), mock.patch("config.backup_security.os.chmod") as m_chmod:
                    with temporary_mysql_defaults_file(from_env=True, temp_dir=tmp_path) as env_cnf:
                        self.assertTrue(env_cnf.is_file())
                        chmod_modes = [call.args[1] for call in m_chmod.call_args_list]
                        self.assertIn(0o600, chmod_modes)
                    self.assertFalse(env_cnf.exists())

            # 4. Rejects newline / NUL injection in credentials
            with self.assertRaises(BackupSecurityError):
                with temporary_mysql_defaults_file(user="bad\n[mysqld]", password="x", temp_dir=tmp_path):
                    pass

            # 5. Atomic rollback when manifest replacement fails (new archive -> no orphan archive left)
            backup_dir = tmp_path / "atomic_backups"
            real_replace = os.replace

            def fail_manifest_replace(src, dst):
                if str(dst).endswith(".sha256.json"):
                    raise OSError("Simulated disk full during manifest replace")
                return real_replace(src, dst)

            with mock.patch("config.backup_security.os.replace", side_effect=fail_manifest_replace):
                failed_new = create_verified_backup_archive(b"SELECT 1;\n", backup_dir, "atomic_new")
            self.assertFalse(failed_new.success)
            self.assertFalse((backup_dir / "atomic_new.sql.gz").exists(), "Orphan archive must be rolled back")
            self.assertFalse((backup_dir / "atomic_new.sha256.json").exists())
            self.assertEqual([p.name for p in backup_dir.iterdir() if p.name.endswith(".tmp")], [])

            # 6. Atomic rollback preserves pre-existing valid backup pair on overwrite failure
            first_ok = create_verified_backup_archive(b"-- v1 valid dump\nSELECT 1;\n", backup_dir, "daily_snap")
            self.assertTrue(first_ok.success)
            orig_bytes = Path(first_ok.archive_path).read_bytes()

            with mock.patch("config.backup_security.os.replace", side_effect=fail_manifest_replace):
                failed_overwrite = create_verified_backup_archive(
                    b"-- v2 failed dump\nSELECT 2;\n", backup_dir, "daily_snap"
                )
            self.assertFalse(failed_overwrite.success)
            self.assertEqual(Path(first_ok.archive_path).read_bytes(), orig_bytes, "Prior valid archive must be restored")
            still_valid, msg = verify_backup_archive(first_ok.archive_path, first_ok.manifest_path)
            self.assertTrue(still_valid, msg=msg)
            self.assertEqual([p.name for p in backup_dir.iterdir() if p.name.endswith(".tmp")], [])


# =============================================================================
# 4. DJANGO ADMIN ACCESS CONTROL, RBAC & DATA PROTECTION TESTS
# =============================================================================


class TestDEP11DjangoAdminSecurity(TestCase):
    def setUp(self):
        self.password = "AdminPass!DEP11#2026"
        self.superuser = User.objects.create_superuser(
            email="dep11.su@alimaama.test",
            password=self.password,
            full_name="DEP11 Superuser",
        )
        provision_user_permissions(self.superuser, profile_name="full_admin")

        self.staff_students_only = User.objects.create_user(
            email="dep11.staff.stu@alimaama.test",
            password=self.password,
            full_name="Staff Students Viewer",
            role="ADMIN",
            is_staff=True,
        )
        UserPermission.objects.filter(user=self.staff_students_only).delete()
        UserPermission.objects.create(user=self.staff_students_only, module="students", can_view=True)

        self.non_staff_admin = User.objects.create_user(
            email="dep11.nonstaff@alimaama.test",
            password=self.password,
            full_name="Non-Staff Admin",
            role="ADMIN",
            is_staff=False,
        )
        provision_user_permissions(self.non_staff_admin, profile_name="full_admin")

        self.teacher_with_staff_flag = User.objects.create_user(
            email="dep11.teacher.staff@alimaama.test",
            password=self.password,
            full_name="Teacher With Staff Flag",
            role="TEACHER",
            is_staff=True,
        )
        provision_user_permissions(self.teacher_with_staff_flag, profile_name="teacher_default")

        self.current_year = AcademicYear.objects.filter(is_current=True).first()
        if not self.current_year:
            self.current_year = AcademicYear.objects.create(
                name="2026-2027",
                start_date=date(2026, 9, 1),
                end_date=date(2027, 6, 30),
                status="ACTIVE",
                is_current=True,
            )
        self.completed_year = AcademicYear.objects.create(
            name="2024-2025",
            start_date=date(2024, 9, 1),
            end_date=date(2025, 6, 30),
            status="COMPLETED",
            is_current=False,
        )

    def test_admin_entry_blocks_anonymous_teacher_and_non_staff_admin(self):
        # 1. Anonymous user redirected to login
        anon_resp = Client().get("/admin/")
        self.assertEqual(anon_resp.status_code, status.HTTP_302_FOUND)
        self.assertIn("/admin/login/", anon_resp["Location"])

        # 2. TEACHER denied even if is_staff=True
        t_client = Client()
        t_client.force_login(self.teacher_with_staff_flag)
        t_resp = t_client.get("/admin/")
        self.assertEqual(t_resp.status_code, status.HTTP_302_FOUND)
        self.assertIn("/admin/login/", t_resp["Location"])

        # 3. Non-staff ADMIN denied
        ns_client = Client()
        ns_client.force_login(self.non_staff_admin)
        ns_resp = ns_client.get("/admin/")
        self.assertEqual(ns_resp.status_code, status.HTTP_302_FOUND)
        self.assertIn("/admin/login/", ns_resp["Location"])

        # 4. Authorized staff ADMIN allowed
        st_client = Client()
        st_client.force_login(self.staff_students_only)
        st_resp = st_client.get("/admin/")
        self.assertEqual(st_resp.status_code, status.HTTP_200_OK)

    def test_admin_model_permissions_and_sensitive_field_protection(self):
        # Unused Group unregistered; delete_selected globally disabled
        self.assertNotIn(Group, admin.site._registry)
        self.assertNotIn("delete_selected", dict(admin.site.actions))

        # OutstandingTokenAdmin hides raw JWT `token` field and is superuser-only read-only
        ot_admin = admin.site._registry[OutstandingToken]
        self.assertIn("token", ot_admin.exclude)
        self.assertNotIn("token", ot_admin.list_display)

        # StudentAdmin list_display minimizes PII (omits date_of_birth & parent_phone)
        stu_admin = admin.site._registry[Student]
        self.assertNotIn("date_of_birth", stu_admin.list_display)
        self.assertNotIn("parent_phone", stu_admin.list_display)

        # Staff user with ONLY students.can_view can view Students changelist but cannot add/delete or access Users/Income
        st_client = Client()
        st_client.force_login(self.staff_students_only)
        self.assertEqual(st_client.get("/admin/students/student/").status_code, status.HTTP_200_OK)
        self.assertEqual(st_client.get("/admin/students/student/add/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(st_client.get("/admin/accounts/user/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(st_client.get("/admin/finances/income/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(st_client.get("/admin/token_blacklist/outstandingtoken/").status_code, status.HTTP_403_FORBIDDEN)

        # Non-superuser staff with users.can_edit cannot modify superuser or escalate is_staff/is_superuser
        UserPermission.objects.create(
            user=self.staff_students_only,
            module="users",
            can_view=True,
            can_edit=True,
            can_delete=True,
        )
        rf = RequestFactory()
        req = rf.get("/admin/accounts/user/")
        req.user = self.staff_students_only
        user_admin = admin.site._registry[User]
        self.assertFalse(user_admin.has_change_permission(req, self.superuser))
        self.assertFalse(user_admin.has_delete_permission(req, self.superuser))
        self.assertFalse(user_admin.has_delete_permission(req, self.staff_students_only))
        ro = user_admin.get_readonly_fields(req, self.non_staff_admin)
        self.assertIn("is_staff", ro)
        self.assertIn("is_superuser", ro)

    def test_admin_preserves_financial_immutability_and_academic_year_lifecycle(self):
        rf = RequestFactory()
        req = rf.get("/admin/")
        req.user = self.superuser

        # 1. Financial immutability: StudentPayment cannot be added, changed, or deleted even by superuser
        pay_admin = admin.site._registry[StudentPayment]
        self.assertTrue(pay_admin.has_view_permission(req))
        self.assertFalse(pay_admin.has_add_permission(req))
        self.assertFalse(pay_admin.has_change_permission(req))
        self.assertFalse(pay_admin.has_delete_permission(req))

        su_client = Client()
        su_client.force_login(self.superuser)
        self.assertEqual(su_client.get("/admin/finances/studentpayment/").status_code, status.HTTP_200_OK)
        self.assertEqual(su_client.get("/admin/finances/studentpayment/add/").status_code, status.HTTP_403_FORBIDDEN)

        # 2. AcademicYear lifecycle protection: COMPLETED cannot be edited; current year cannot be deleted
        ay_admin = admin.site._registry[AcademicYear]
        self.assertFalse(ay_admin.has_change_permission(req, self.completed_year))
        self.assertFalse(ay_admin.has_delete_permission(req, self.current_year))
        with self.assertRaises(PermissionDenied):
            ay_admin.delete_queryset(req, AcademicYear.objects.filter(pk=self.current_year.pk))
        self.assertTrue(AcademicYear.objects.filter(pk=self.current_year.pk).exists())

    def test_configurable_admin_url_validation(self):
        env_ok = os.environ.copy()
        env_ok.update({"DJANGO_ADMIN_URL": "ops-alimaama-console/", "DB_ENGINE": "sqlite", "SQLITE_DB_NAME": ":memory:"})
        res_ok = subprocess.run(
            [
                sys.executable,
                "-c",
                "import os, django; os.environ['DJANGO_SETTINGS_MODULE']='config.settings'; django.setup(); "
                "from django.conf import settings; assert settings.DJANGO_ADMIN_URL == 'ops-alimaama-console/'; print('ADMIN_URL_OK')",
            ],
            cwd=str(BACKEND_DIR),
            env=env_ok,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertEqual(res_ok.returncode, 0, msg=res_ok.stderr)
        self.assertIn("ADMIN_URL_OK", res_ok.stdout)

        # Colliding with api/ must fail startup validation
        env_bad = os.environ.copy()
        env_bad.update({"DJANGO_ADMIN_URL": "api/v1/admin/", "DB_ENGINE": "sqlite", "SQLITE_DB_NAME": ":memory:"})
        res_bad = subprocess.run(
            [sys.executable, "-c", "import os, django; os.environ['DJANGO_SETTINGS_MODULE']='config.settings'; django.setup()"],
            cwd=str(BACKEND_DIR),
            env=env_bad,
            capture_output=True,
            text=True,
            timeout=90,
        )
        self.assertNotEqual(res_bad.returncode, 0)
        self.assertIn("ImproperlyConfigured", res_bad.stderr)

    def test_admin_inline_rbac_for_user_permissions_and_invoice_items(self):
        # Create representative invoice + invoice item for InvoiceItemInline tests
        classroom = Classroom.objects.create(
            name="Grade 1",
            section="A",
            academic_year=self.current_year.name,
            capacity=30,
        )
        student = Student.objects.create(
            admission_number="STD-2026-8801",
            full_name="Inline Audit Student",
            gender="Male",
            date_of_birth=date(2016, 5, 10),
            parent_phone="063-8888801",
            classroom=classroom,
            registration_date=date(2026, 9, 1),
        )
        fee = FeeStructure.objects.create(
            name="Tuition Fee",
            code="DEP11-TUI",
            fee_category="Class Fee",
            default_amount=Decimal("45.00"),
            currency="$",
            billing_frequency="Monthly",
            is_active=True,
        )
        invoice = StudentInvoice.objects.create(
            invoice_number="INV-2026-DEP11-1",
            student=student,
            month="2026-09",
            total_amount_due=Decimal("45.00"),
            total_amount_paid=Decimal("0.00"),
            due_date=date(2026, 9, 15),
            status="Unpaid",
        )
        InvoiceItem.objects.create(
            invoice=invoice,
            fee_structure=fee,
            description="September Tuition",
            amount=Decimal("45.00"),
        )

        # 1. Superuser sees BOTH UserPermissionInline and read-only InvoiceItemInline
        su_client = Client()
        su_client.force_login(self.superuser)
        r_su_user = su_client.get(f"/admin/accounts/user/{self.non_staff_admin.pk}/change/")
        self.assertEqual(r_su_user.status_code, status.HTTP_200_OK)
        self.assertIn("module_permissions-TOTAL_FORMS", r_su_user.content.decode("utf-8"))

        r_su_inv = su_client.get(f"/admin/finances/studentinvoice/{invoice.pk}/change/")
        self.assertEqual(r_su_inv.status_code, status.HTTP_200_OK)
        inv_html = r_su_inv.content.decode("utf-8")
        self.assertIn("September Tuition", inv_html)

        # InvoiceItemInline is strictly read-only even for superuser (preserves financial immutability)
        inv_admin = admin.site._registry[StudentInvoice]
        rf = RequestFactory()
        su_req = rf.get("/")
        su_req.user = self.superuser
        inv_inline = inv_admin.get_inline_instances(su_req)[0]
        self.assertTrue(inv_inline.has_view_permission(su_req, invoice))
        self.assertFalse(inv_inline.has_add_permission(su_req, invoice))
        self.assertFalse(inv_inline.has_change_permission(su_req, invoice))
        self.assertFalse(inv_inline.has_delete_permission(su_req, invoice))

        # 2. Authorized ADMIN staff with users.can_view + users.can_edit sees UserPermissionInline
        #    on another non-superuser user, but CANNOT edit their own permissions or escalate
        user_mgr = User.objects.create_user(
            email="dep11.usermgr@alimaama.test",
            password=self.password,
            full_name="Staff User Manager",
            role="ADMIN",
            is_staff=True,
        )
        UserPermission.objects.filter(user=user_mgr).delete()
        UserPermission.objects.create(user=user_mgr, module="users", can_view=True, can_edit=True)

        mgr_client = Client()
        mgr_client.force_login(user_mgr)
        r_mgr_target = mgr_client.get(f"/admin/accounts/user/{self.non_staff_admin.pk}/change/")
        self.assertEqual(r_mgr_target.status_code, status.HTTP_200_OK)
        self.assertIn("module_permissions-TOTAL_FORMS", r_mgr_target.content.decode("utf-8"))

        # Non-superuser staff cannot edit their own permissions inline
        user_admin = admin.site._registry[User]
        mgr_req = rf.get("/")
        mgr_req.user = user_mgr
        perm_inline = user_admin.get_inline_instances(mgr_req)[0]
        self.assertTrue(perm_inline.has_view_permission(mgr_req, user_mgr))
        self.assertFalse(perm_inline.has_change_permission(mgr_req, user_mgr))
        self.assertFalse(perm_inline.has_add_permission(mgr_req, user_mgr))
        self.assertFalse(perm_inline.has_change_permission(mgr_req, self.superuser))

        # Permission escalation attempt via inline POST (staff lacks payments.can_view) -> 403
        target_plain = User.objects.create_user(
            email="dep11.plain@alimaama.test",
            password=self.password,
            full_name="Plain Target Admin",
            role="ADMIN",
            is_staff=False,
        )
        UserPermission.objects.filter(user=target_plain).delete()
        esc_post = mgr_client.post(
            f"/admin/accounts/user/{target_plain.pk}/change/",
            {
                "email": target_plain.email,
                "full_name": target_plain.full_name,
                "role": "ADMIN",
                "status": "Active",
                "is_active": "on",
                "module_permissions-TOTAL_FORMS": "1",
                "module_permissions-INITIAL_FORMS": "0",
                "module_permissions-MIN_NUM_FORMS": "0",
                "module_permissions-MAX_NUM_FORMS": "1000",
                "module_permissions-0-module": "payments",
                "module_permissions-0-can_view": "on",
            },
        )
        self.assertEqual(esc_post.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(UserPermission.objects.filter(user=target_plain, module="payments").exists())

        # 3. View-only ADMIN staff (users.can_view without users.can_edit) cannot submit inline POST
        view_only = User.objects.create_user(
            email="dep11.viewonly@alimaama.test",
            password=self.password,
            full_name="View Only Users Staff",
            role="ADMIN",
            is_staff=True,
        )
        UserPermission.objects.filter(user=view_only).delete()
        UserPermission.objects.create(user=view_only, module="users", can_view=True, can_edit=False)
        vo_client = Client()
        vo_client.force_login(view_only)
        vo_post = vo_client.post(
            f"/admin/accounts/user/{target_plain.pk}/change/",
            {
                "email": target_plain.email,
                "full_name": target_plain.full_name,
                "role": "ADMIN",
                "status": "Active",
                "is_active": "on",
                "module_permissions-TOTAL_FORMS": "1",
                "module_permissions-INITIAL_FORMS": "0",
                "module_permissions-MIN_NUM_FORMS": "0",
                "module_permissions-MAX_NUM_FORMS": "1000",
                "module_permissions-0-module": "students",
                "module_permissions-0-can_view": "on",
            },
        )
        self.assertEqual(vo_post.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(UserPermission.objects.filter(user=target_plain, module="students").exists())

        # 4. Authorized fees.can_view staff sees InvoiceItemInline read-only; forged inline POST cannot add items
        fee_viewer = User.objects.create_user(
            email="dep11.feeview@alimaama.test",
            password=self.password,
            full_name="Fee Viewer Staff",
            role="ADMIN",
            is_staff=True,
        )
        UserPermission.objects.filter(user=fee_viewer).delete()
        UserPermission.objects.create(user=fee_viewer, module="fees", can_view=True, can_edit=True)
        fv_client = Client()
        fv_client.force_login(fee_viewer)
        r_fv_inv = fv_client.get(f"/admin/finances/studentinvoice/{invoice.pk}/change/")
        self.assertEqual(r_fv_inv.status_code, status.HTTP_200_OK)
        self.assertIn("September Tuition", r_fv_inv.content.decode("utf-8"))
        fv_client.post(
            f"/admin/finances/studentinvoice/{invoice.pk}/change/",
            {
                "student": str(student.pk),
                "month": "2026-09",
                "total_amount_due": "45.00",
                "due_date": "2026-09-15",
                "status": "Unpaid",
                "items-TOTAL_FORMS": "2",
                "items-INITIAL_FORMS": "1",
                "items-MIN_NUM_FORMS": "0",
                "items-MAX_NUM_FORMS": "1000",
                "items-1-fee_structure": str(fee.pk),
                "items-1-description": "Forged Line Item",
                "items-1-amount": "999.00",
            },
        )
        self.assertFalse(InvoiceItem.objects.filter(invoice=invoice, description="Forged Line Item").exists())

        # 5. Unauthorized ADMIN staff and TEACHER are denied both inlines
        unauth_req = rf.get("/")
        unauth_req.user = self.staff_students_only
        self.assertFalse(perm_inline.has_view_permission(unauth_req, target_plain))
        self.assertFalse(inv_inline.has_view_permission(unauth_req, invoice))

        teacher_req = rf.get("/")
        teacher_req.user = self.teacher_with_staff_flag
        self.assertFalse(perm_inline.has_view_permission(teacher_req, target_plain))
        self.assertFalse(perm_inline.has_change_permission(teacher_req, target_plain))
        self.assertFalse(inv_inline.has_view_permission(teacher_req, invoice))

        # 6. Teacher Hard Safety Ceiling enforced on inline submission even by superuser
        su_ceiling_post = su_client.post(
            f"/admin/accounts/user/{self.teacher_with_staff_flag.pk}/change/",
            {
                "email": self.teacher_with_staff_flag.email,
                "full_name": self.teacher_with_staff_flag.full_name,
                "role": "TEACHER",
                "status": "Active",
                "is_active": "on",
                "module_permissions-TOTAL_FORMS": "1",
                "module_permissions-INITIAL_FORMS": "0",
                "module_permissions-MIN_NUM_FORMS": "0",
                "module_permissions-MAX_NUM_FORMS": "1000",
                "module_permissions-0-module": "payments",
                "module_permissions-0-can_view": "on",
            },
        )
        self.assertEqual(su_ceiling_post.status_code, status.HTTP_200_OK)
        self.assertFalse(UserPermission.objects.filter(user=self.teacher_with_staff_flag, module="payments").exists())
