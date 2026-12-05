import importlib
import datetime
from decimal import Decimal
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

from django.core.management.base import CommandError
from django.test import SimpleTestCase
from django.test import TestCase

from apps.academics.models import Classroom
from apps.finances.models import FeeStructure, MonthlyFeeStructure
from apps.finances.management.commands.preflight_finance_migrations import Command


migration = importlib.import_module(
    "apps.finances.migrations.0005_remove_feestructure_chk_fee_category_and_more"
)


class FinanceMigrationPreflightTests(SimpleTestCase):
    def test_backfill_name_is_bounded_meaningful_and_uuid_unique(self):
        effective_from = __import__("datetime").date(2026, 9, 1)
        plan_id = "12345678-1234-5678-1234-567812345678"
        name = migration.generated_monthly_fee_name("Grade " + "X" * 120, effective_from, plan_id)
        self.assertLessEqual(len(name), 100)
        self.assertTrue(name.startswith("Grade "))
        self.assertIn("Monthly Fee — 2026-09", name)
        self.assertIn(plan_id, name)
        self.assertNotEqual(
            name,
            migration.generated_monthly_fee_name("Grade " + "X" * 120, effective_from, plan_id[:-1] + "9"),
        )

    def test_backfill_rejects_decimal_overflow_and_precision_without_rounding(self):
        plan_id = "plan-overflow-uuid"
        with self.assertRaisesRegex(migration.MonthlyFeeBackfillError, plan_id):
            migration.validate_monthly_fee_total(plan_id, "100000000.00")
        with self.assertRaisesRegex(migration.MonthlyFeeBackfillError, plan_id):
            migration.validate_monthly_fee_total(plan_id, "12.345")
        self.assertEqual(
            migration.validate_monthly_fee_total(plan_id, "99999999.99"),
            migration.FEE_AMOUNT_MAX,
        )

    def test_preflight_refuses_non_mysql_without_running_queries(self):
        command = Command(stdout=StringIO(), stderr=StringIO())
        sqlite_connection = SimpleNamespace(vendor="sqlite")
        with patch(
            "apps.finances.management.commands.preflight_finance_migrations.connections"
        ) as connections:
            connections.__getitem__.return_value = sqlite_connection
            with self.assertRaisesRegex(CommandError, "requires a MySQL"):
                command.handle(database="default")
        connections.__getitem__.assert_called_once_with("default")

    def test_preflight_mysql_path_uses_select_only_and_reports_pending_dependencies(self):
        class Cursor:
            def __init__(self):
                self.rows = []
                self.statements = []

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def execute(self, sql, params=None):
                self.statements.append(sql.strip())
                normalized = " ".join(sql.split()).upper()
                if normalized.startswith("SELECT DATABASE(), VERSION()"):
                    self.rows = [("alimaama_test", "8.4.2")]
                elif "FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = %S" in normalized and "TABLE_NAME IN" not in normalized:
                    self.rows = [("studently_classes",), ("studently_fee_structures",),
                                 ("studently_student_payments",), ("studently_users",),
                                 ("django_migrations",)]
                elif "FROM DJANGO_MIGRATIONS" in normalized:
                    self.rows = [("academics", "0001_initial"), ("accounts", "0001_initial"),
                                 ("finances", "0003_studentpayment_no_replace_trigger")]
                elif "TABLE_NAME IN" in normalized and "INFORMATION_SCHEMA.TABLES" in normalized:
                    self.rows = [("studently_classes", "InnoDB"), ("studently_fee_structures", "InnoDB"),
                                 ("studently_student_payments", "InnoDB"), ("studently_users", "InnoDB")]
                elif "INFORMATION_SCHEMA.COLUMNS" in normalized:
                    self.rows = [
                        ("studently_classes", "id", "char(32)", "NO", 32, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                        ("studently_fee_structures", "id", "char(32)", "NO", 32, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                        ("studently_fee_structures", "name", "varchar(100)", "NO", 100, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                        ("studently_fee_structures", "code", "varchar(30)", "NO", 30, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                        ("studently_fee_structures", "fee_category", "varchar(30)", "NO", 30, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                        ("studently_fee_structures", "default_amount", "decimal(10,2)", "NO", None, 10, 2, None, None),
                        ("studently_fee_structures", "currency", "varchar(10)", "NO", 10, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                        ("studently_fee_structures", "billing_frequency", "varchar(20)", "NO", 20, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                        ("studently_fee_structures", "is_active", "tinyint(1)", "NO", None, None, None, None, None),
                        ("studently_student_payments", "id", "char(32)", "NO", 32, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                        ("studently_student_payments", "fee_category", "varchar(30)", "NO", 30, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                        ("studently_users", "id", "char(32)", "NO", 32, None, None, "utf8mb4", "utf8mb4_unicode_ci"),
                    ]
                elif "INFORMATION_SCHEMA.TABLE_CONSTRAINTS" in normalized:
                    if "CONSTRAINT_NAME IN" in normalized:
                        self.rows = [("chk_fee_category", "studently_fee_structures"),
                                     ("chk_payment_fee_category", "studently_student_payments")]
                    else:
                        self.rows = [("chk_fee_category",)] if params[1] == "studently_fee_structures" else [("chk_payment_fee_category",)]
                elif "INFORMATION_SCHEMA.TRIGGERS" in normalized:
                    self.rows = [
                        ("trg_studently_payments_no_update", "UPDATE", "BEFORE", "SIGNAL SQLSTATE '45000'"),
                        ("trg_studently_payments_no_delete", "DELETE", "BEFORE", "SIGNAL SQLSTATE '45000'"),
                    ]
                else:
                    self.rows = []

            def fetchone(self):
                return self.rows.pop(0)

            def fetchall(self):
                rows, self.rows = self.rows, []
                return rows

            def close(self):
                return None

        cursor = Cursor()
        raw_state = {}

        class RawConnection:
            def cursor(self):
                return cursor

            def close(self):
                raw_state["closed"] = True

        def connect(**params):
            raw_state["params"] = params
            return RawConnection()

        mysql_connection = SimpleNamespace(
            vendor="mysql",
            get_connection_params=lambda: {"init_command": "SET SESSION sql_mode='STRICT_ALL_TABLES'", "charset": "utf8mb4"},
            Database=SimpleNamespace(connect=connect),
        )
        command = Command(stdout=StringIO(), stderr=StringIO())
        with patch(
            "apps.finances.management.commands.preflight_finance_migrations.connections"
        ) as connections:
            connections.__getitem__.return_value = mysql_connection
            with self.assertRaisesRegex(CommandError, "blocker"):
                command.handle(database="default")
        self.assertTrue(cursor.statements)
        self.assertTrue(all(statement.upper().startswith("SELECT") for statement in cursor.statements))
        self.assertNotIn("init_command", raw_state["params"])
        self.assertTrue(raw_state["closed"])
        self.assertIn("students.0002_studentadmissionsequence", command.stdout.getvalue())


class MonthlyFeeBackfillTests(TestCase):
    def setUp(self):
        self.classroom = Classroom.objects.create(
            name="Grade " + "LongName" * 15,
            section="A",
            academic_year="2026-2027",
        )

    def _fee(self, code, category, amount):
        return FeeStructure.objects.create(
            name=f"{category} source",
            code=code,
            fee_category=category,
            default_amount=Decimal(amount),
            currency="USD",
            billing_frequency="Monthly",
        )

    def _plan(self, class_amount="12.00", school_amount="13.50", other_amount="1.25"):
        return MonthlyFeeStructure.objects.create(
            classroom=self.classroom,
            academic_year="2026-2027",
            effective_from=datetime.date(2026, 9, 1),
            class_fee_structure=self._fee(f"C-{class_amount}-{FeeStructure.objects.count()}", "Class Fee", class_amount),
            school_fee_structure=self._fee(f"S-{school_amount}-{FeeStructure.objects.count()}", "School Fee", school_amount),
            other_fee_structure=self._fee(f"O-{other_amount}-{FeeStructure.objects.count()}", "Other", other_amount),
        )

    def _run_backfill(self):
        registry = SimpleNamespace(get_model=lambda app, name: {
            "MonthlyFeeStructure": MonthlyFeeStructure,
            "FeeStructure": FeeStructure,
        }[name])
        editor = SimpleNamespace(connection=SimpleNamespace(alias="default"))
        migration.snapshot_existing_monthly_totals(registry, editor)

    def test_backfill_uses_exact_sum_and_caps_name_without_touching_components(self):
        plan = self._plan()
        source_ids = [plan.class_fee_structure_id, plan.school_fee_structure_id, plan.other_fee_structure_id]
        self._run_backfill()
        plan.refresh_from_db()
        self.assertEqual(plan.monthly_fee_structure.default_amount, Decimal("26.75"))
        self.assertLessEqual(len(plan.monthly_fee_structure.name), 100)
        self.assertIn(str(plan.pk), plan.monthly_fee_structure.name)
        self.assertEqual(
            set(FeeStructure.objects.filter(pk__in=source_ids).values_list("pk", flat=True)),
            set(source_ids),
        )

    def test_overflow_fails_with_plan_id_before_any_snapshot_is_inserted(self):
        plan = self._plan("99999999.99", "99999999.99", "0.00")
        with self.assertRaisesRegex(migration.MonthlyFeeBackfillError, str(plan.pk)):
            self._run_backfill()
        plan.refresh_from_db()
        self.assertIsNone(plan.monthly_fee_structure_id)
        self.assertFalse(FeeStructure.objects.filter(code=f"MFS{str(plan.pk).replace('-', '')[:20]}M").exists())
