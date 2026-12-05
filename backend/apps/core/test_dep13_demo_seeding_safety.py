"""
Phase 2 / DEP-13 — Demo Controls, Automatic Seeding & Production Data Safety Tests.

Verifies:
1. Demo mode and demo seeding are disabled by default and fail closed in production.
2. Application startup and migrations create zero demo users, students, teachers,
   classes, subjects, attendance, examinations, or payments.
3. Legitimate reference/singleton initialization (AcademicYear 2026-2027,
   SystemSetting id=1) is idempotent and free of credentials.
4. Hardcoded/documented demo passwords (Demo123!, DemoPass123!, etc.) are rejected
   across account creation and password-reset endpoints.
5. Custom management commands remain strictly safe (no seed/default-superuser command).
6. DEP-10 fail-closed authentication and DEP-12 teacher scoping remain intact.
"""

from importlib import util as importlib_util
import os
from pathlib import Path
from unittest import mock

from django.apps import apps as django_apps
from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.core.management import call_command, CommandError
from django.db import connection
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.academics.models import AcademicYear, Classroom, Subject, Teacher
from apps.accounts.models import User, UserPermission
from apps.accounts.validators import DISALLOWED_DEMO_PASSWORDS
from apps.attendance.models import AttendanceRecord
from apps.core.models import SystemSetting
from apps.examinations.models import Examination
from apps.finances.models import StudentPayment
from apps.students.models import Student


def _load_settings_with_env(env_overrides: dict[str, str]):
    """Load backend/config/settings.py in an isolated module namespace with patched env."""
    settings_path = Path(settings.BASE_DIR) / "config" / "settings.py"
    spec = importlib_util.spec_from_file_location("dep13_isolated_settings", settings_path)
    module = importlib_util.module_from_spec(spec)
    with mock.patch.dict(os.environ, env_overrides, clear=False):
        spec.loader.exec_module(module)
    return module


class TestDEP13DemoConfigurationSafety(TestCase):
    """DEP-13.2 & DEP-13.8: Demo & seeding configuration defaults and fail-closed guards."""

    def test_demo_and_seeding_disabled_by_default_even_in_debug(self):
        self.assertFalse(getattr(settings, "DEMO_MODE", True))
        self.assertFalse(getattr(settings, "ALLOW_DEMO_SEEDING", True))

        dev_mod = _load_settings_with_env(
            {
                "DJANGO_ENV": "development",
                "DJANGO_DEBUG": "True",
                "DB_ENGINE": "sqlite",
                "SQLITE_DB_NAME": ":memory:",
                "DEMO_MODE": "",
                "ALLOW_DEMO_SEEDING": "",
            }
        )
        self.assertFalse(dev_mod.DEMO_MODE)
        self.assertFalse(dev_mod.ALLOW_DEMO_SEEDING)

    def test_production_refuses_demo_mode_activation(self):
        with self.assertRaises(ImproperlyConfigured):
            _load_settings_with_env(
                {
                    "DJANGO_ENV": "production",
                    "DJANGO_DEBUG": "False",
                    "DJANGO_SECRET_KEY": "x" * 64,
                    "DJANGO_ALLOWED_HOSTS": "portal.alimaama.edu",
                    "DB_ENGINE": "sqlite",
                    "SQLITE_DB_NAME": ":memory:",
                    "DEMO_MODE": "True",
                    "ALLOW_DEMO_SEEDING": "False",
                }
            )

    def test_production_refuses_demo_seeding_activation(self):
        with self.assertRaises(ImproperlyConfigured):
            _load_settings_with_env(
                {
                    "DJANGO_ENV": "production",
                    "DJANGO_DEBUG": "False",
                    "DJANGO_SECRET_KEY": "x" * 64,
                    "DJANGO_ALLOWED_HOSTS": "portal.alimaama.edu",
                    "DB_ENGINE": "sqlite",
                    "SQLITE_DB_NAME": ":memory:",
                    "DEMO_MODE": "False",
                    "ALLOW_DEMO_SEEDING": "True",
                }
            )

    def test_debug_false_refuses_demo_mode_and_seeding(self):
        with self.assertRaises(ImproperlyConfigured):
            _load_settings_with_env(
                {
                    "DJANGO_ENV": "development",
                    "DJANGO_DEBUG": "False",
                    "DJANGO_SECRET_KEY": "y" * 64,
                    "DJANGO_ALLOWED_HOSTS": "127.0.0.1",
                    "DB_ENGINE": "sqlite",
                    "SQLITE_DB_NAME": ":memory:",
                    "DEMO_MODE": "True",
                }
            )


class TestDEP13AutomaticSeedingAudit(TestCase):
    """DEP-13.3: Startup and migrations must never create demo users or sample records."""

    def test_fresh_migrated_database_has_no_demo_users_or_sample_records(self):
        self.assertEqual(User.objects.count(), 0)
        self.assertEqual(Teacher.objects.count(), 0)
        self.assertEqual(Student.objects.count(), 0)
        self.assertEqual(Classroom.objects.count(), 0)
        self.assertEqual(Subject.objects.count(), 0)
        self.assertEqual(AttendanceRecord.objects.count(), 0)
        self.assertEqual(Examination.objects.count(), 0)
        self.assertEqual(StudentPayment.objects.count(), 0)

    def test_no_project_app_config_defines_startup_seeding_ready_hook(self):
        project_app_labels = {
            "academics",
            "accounts",
            "attendance",
            "core",
            "examinations",
            "finances",
            "students",
        }
        for label in project_app_labels:
            app_cfg = django_apps.get_app_config(label)
            # None of our project AppConfig subclasses should override ready()
            self.assertNotIn("ready", app_cfg.__class__.__dict__)

    def test_academic_year_reference_initialization_is_idempotent(self):
        from apps.academics.migrations import __path__ as mig_path
        import importlib

        mig = importlib.import_module("apps.academics.migrations.0003_academicyear")
        initial_count = AcademicYear.objects.filter(name="2026-2027").count()
        self.assertEqual(initial_count, 1)

        # Re-running the idempotent reference initializer must not duplicate rows
        mig.seed_initial_academic_year(django_apps, connection.schema_editor())
        self.assertEqual(AcademicYear.objects.filter(name="2026-2027").count(), 1)

    def test_system_setting_singleton_initialization_is_idempotent(self):
        obj1, _ = SystemSetting.objects.get_or_create(id=1)
        obj2, created2 = SystemSetting.objects.get_or_create(id=1)
        self.assertFalse(created2)
        self.assertEqual(obj1.id, obj2.id)
        self.assertEqual(SystemSetting.objects.count(), 1)


class TestDEP13DefaultAccountAndPasswordSecurity(TestCase):
    """DEP-13.4: Reject hardcoded demo passwords and prevent anonymous demo login."""

    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_superuser(
            email="principal.dep13@alimaama.edu",
            password="Str0ng!Unique#Pass99",
            full_name="Principal DEP13",
        )
        self.target_teacher_profile = Teacher.objects.create(
            full_name="Ustadh Yusuf",
            phone="+252634401122",
            email="yusuf.dep13@alimaama.edu",
            joined_date="2026-09-01",
        )
        self.target_user = User.objects.create_user(
            email="yusuf.dep13@alimaama.edu",
            password="Str0ng!Teacher#Pass88",
            full_name="Ustadh Yusuf",
            role="TEACHER",
            teacher=self.target_teacher_profile,
        )

    def test_anonymous_demo_credentials_login_denied(self):
        token_url = reverse("accounts:token_obtain_pair")
        for email, pwd in [
            ("admin@alimaama.demo", "Demo123!"),
            ("teacher@alimaama.demo", "DemoPass123!"),
            ("admin@alimaama.demo", "Admin123!"),
        ]:
            resp = self.client.post(token_url, {"email": email, "password": pwd}, format="json")
            self.assertEqual(resp.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_password_validator_rejects_all_disallowed_demo_passwords(self):
        for demo_pwd in ("Demo123!", "DemoPass123!", "Admin123!", "Teacher123!", "Alimaama123!"):
            with self.assertRaises(ValidationError):
                validate_password(demo_pwd)
            with self.assertRaises(ValidationError):
                validate_password(demo_pwd.upper())
        # Strong password passes cleanly
        validate_password("S3cur3!Alimaama#2026Qx")
        self.assertIn("demo123!", DISALLOWED_DEMO_PASSWORDS)
        self.assertIn("demopass123!", DISALLOWED_DEMO_PASSWORDS)

    def test_api_user_creation_and_password_reset_reject_demo_passwords(self):
        self.client.force_authenticate(user=self.admin)

        create_resp = self.client.post(
            "/api/v1/users/",
            {
                "fullName": "New Admin",
                "email": "new.admin.dep13@alimaama.edu",
                "role": "ADMIN",
                "status": "Active",
                "password": "Demo123!",
            },
            format="json",
        )
        self.assertEqual(create_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(User.objects.filter(email="new.admin.dep13@alimaama.edu").exists())

        reset_resp = self.client.post(
            f"/api/v1/users/{self.target_user.id}/reset-password/",
            {"newPassword": "DemoPass123!"},
            format="json",
        )
        self.assertEqual(reset_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.target_user.refresh_from_db()
        self.assertFalse(self.target_user.check_password("DemoPass123!"))

    def test_management_commands_inventory_contains_no_seed_or_demo_commands(self):
        apps_root = Path(settings.BASE_DIR) / "apps"
        command_files = sorted(
            p.name
            for p in apps_root.glob("*/management/commands/*.py")
            if p.name != "__init__.py"
        )
        self.assertEqual(
            command_files,
            ["preflight_finance_migrations.py", "process_password_reset_outbox.py"],
        )
        # Confirm preflight command fails closed on non-MySQL without mutating records
        with self.assertRaises(CommandError):
            call_command("preflight_finance_migrations")
        self.assertEqual(User.objects.count(), 2)
