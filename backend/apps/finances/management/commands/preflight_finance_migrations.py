"""Read-only MySQL preflight for finance migrations 0004–0006.

Every query in this command is a SELECT against the current schema, metadata, or
rows. It never calls migrate, MigrationExecutor, or any write-capable service.
"""

from decimal import Decimal
import importlib
from contextlib import contextmanager

from django.core.management.base import BaseCommand, CommandError
from django.db import connections


TARGET_MIGRATIONS = [
    ("finances", "0004_monthlyfeestructure"),
    ("finances", "0005_remove_feestructure_chk_fee_category_and_more"),
    ("finances", "0006_remove_studentpayment_chk_payment_fee_category_and_more"),
]
REQUIRED_MIGRATIONS = [
    ("academics", "0001_initial"),
    ("accounts", "0001_initial"),
    ("finances", "0003_studentpayment_no_replace_trigger"),
    ("students", "0002_studentadmissionsequence"),
]
TABLES = {
    "classes": "studently_classes",
    "fees": "studently_fee_structures",
    "monthly": "studently_monthly_fee_structures",
    "payments": "studently_student_payments",
    "users": "studently_users",
    "migration_history": "django_migrations",
    "admission_sequences": "studently_student_admission_sequences",
}
REQUIRED_PAYMENT_TRIGGERS = {
    ("trg_studently_payments_no_update", "UPDATE", "BEFORE"),
    ("trg_studently_payments_no_delete", "DELETE", "BEFORE"),
}


@contextmanager
def read_only_mysql_cursor(connection):
    """Open a driver connection without Django's SET SESSION init statements."""
    params = connection.get_connection_params()
    # Project connection options include a session init command and isolation
    # setup. Neither is needed for SELECT inspection, so omit them entirely.
    params.pop("init_command", None)
    raw_connection = connection.Database.connect(**params)
    cursor = raw_connection.cursor()
    try:
        yield cursor
    finally:
        cursor.close()
        raw_connection.close()


class Command(BaseCommand):
    help = "Read-only MySQL 8.4 preflight for finance migrations 0004–0006."

    def add_arguments(self, parser):
        parser.add_argument("--database", default="default")

    def handle(self, *args, **options):
        connection = connections[options["database"]]
        if connection.vendor != "mysql":
            raise CommandError(
                "This preflight requires a MySQL connection. No database queries were run."
            )

        checks = []
        blockers = []
        with read_only_mysql_cursor(connection) as cursor:
            cursor.execute("SELECT DATABASE(), VERSION()")
            database_name, server_version = cursor.fetchone()
            checks.append(f"Database: {database_name}; server: {server_version}")
            if "8.4" not in str(server_version):
                blockers.append(f"Expected MySQL 8.4, found server version {server_version}.")

            cursor.execute(
                "SELECT TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = %s",
                [database_name],
            )
            tables = {row[0] for row in cursor.fetchall()}
            missing_tables = [
                TABLES[key] for key in ("classes", "fees", "payments", "users", "migration_history")
                if TABLES[key] not in tables
            ]
            if missing_tables:
                blockers.append("Required existing tables are missing: " + ", ".join(missing_tables))
            required_files = [
                (app, name) for app, name in TARGET_MIGRATIONS + REQUIRED_MIGRATIONS
            ]
            from pathlib import Path
            backend_root = Path(__file__).resolve().parents[4]
            for app, name in required_files:
                path = backend_root / "apps" / app / "migrations" / f"{name}.py"
                if not path.is_file():
                    blockers.append(f"Required migration file is missing: {app}.{name}.")

            if TABLES["migration_history"] not in tables:
                raise CommandError("django_migrations is missing; migration history cannot be verified.")
            cursor.execute(
                "SELECT app, name FROM django_migrations WHERE app IN (%s, %s, %s, %s)",
                ["academics", "accounts", "finances", "students"],
            )
            applied = {(row[0], row[1]) for row in cursor.fetchall()}

            for app, name in REQUIRED_MIGRATIONS:
                label = f"{app}.{name}"
                if (app, name) not in applied:
                    checks.append(f"Dependency pending: {label}")
                    if app == "students" and name == "0002_studentadmissionsequence":
                        if TABLES["admission_sequences"] in tables:
                            blockers.append(
                                "students.0002_studentadmissionsequence is unapplied but its target table "
                                "already exists; investigate partial application before proceeding."
                            )
                        else:
                            blockers.append(
                                "students.0002_studentadmissionsequence is a pending dependency; review its "
                                "creation of studently_student_admission_sequences before this rollout."
                            )
                else:
                    checks.append(f"Dependency applied: {label}")

            target_states = [(app, name, (app, name) in applied) for app, name in TARGET_MIGRATIONS]
            applied_targets = sum(state for _, _, state in target_states)
            for app, name, state in target_states:
                checks.append(f"Target {'already applied' if state else 'pending'}: {app}.{name}")
            if applied_targets:
                blockers.append(
                    f"{applied_targets} of the 3 target migrations are already recorded; this is not a clean "
                    "pre-migration baseline. Inspect migration history and schema manually."
                )

            # Read schema metadata without SHOW/PRAGMA or any DDL.
            cursor.execute(
                "SELECT TABLE_NAME, ENGINE FROM INFORMATION_SCHEMA.TABLES "
                "WHERE TABLE_SCHEMA = %s AND TABLE_NAME IN (%s, %s, %s, %s)",
                [database_name, TABLES["classes"], TABLES["fees"], TABLES["payments"], TABLES["users"]],
            )
            engines = {name: engine for name, engine in cursor.fetchall()}
            for key in ("classes", "fees", "payments", "users"):
                table = TABLES[key]
                if engines.get(table, "").upper() != "INNODB":
                    blockers.append(f"{table} uses {engines.get(table) or 'an unknown engine'}, not InnoDB.")

            cursor.execute(
                "SELECT TABLE_NAME, COLUMN_NAME, COLUMN_TYPE, IS_NULLABLE, "
                "CHARACTER_MAXIMUM_LENGTH, NUMERIC_PRECISION, NUMERIC_SCALE, "
                "CHARACTER_SET_NAME, COLLATION_NAME FROM INFORMATION_SCHEMA.COLUMNS "
                "WHERE TABLE_SCHEMA = %s AND TABLE_NAME IN (%s, %s, %s, %s)",
                [database_name, TABLES["classes"], TABLES["fees"], TABLES["payments"], TABLES["users"]],
            )
            columns = {(table, column): (kind, nullable, max_len, precision, scale, charset, collation)
                       for table, column, kind, nullable, max_len, precision, scale, charset, collation
                       in cursor.fetchall()}
            required_columns = {
                TABLES["classes"]: {"id", "name"},
                TABLES["fees"]: {"id", "name", "code", "fee_category", "default_amount", "currency", "billing_frequency", "is_active"},
                TABLES["payments"]: {"id", "fee_category"},
                TABLES["users"]: {"id"},
            }
            available_columns = {table: {column for candidate_table, column in columns if candidate_table == table}
                                 for table in required_columns}
            for table, required in required_columns.items():
                missing = required - available_columns[table]
                if missing:
                    blockers.append(f"{table} is missing required columns: {', '.join(sorted(missing))}.")
            id_columns = [
                (TABLES["classes"], "id"), (TABLES["fees"], "id"), (TABLES["users"], "id")
            ]
            id_types = [columns.get(key, (None,))[0] for key in id_columns]
            if any(value is None for value in id_types) or len({str(value).lower() for value in id_types}) != 1:
                blockers.append(f"UUID FK target types are missing or incompatible: {id_types}.")
            elif not all("char(32)" in str(value).lower() for value in id_types):
                blockers.append(f"Expected Django UUID FK target types CHAR(32), found {id_types}.")
            elif len({columns.get(key, (None,) * 7)[5] for key in id_columns}) > 1 or len(
                {columns.get(key, (None,) * 7)[6] for key in id_columns}
            ) > 1:
                blockers.append("UUID FK target columns have incompatible character sets or collations.")
            else:
                checks.append("Classroom, fee, and user UUID columns have compatible CHAR(32) types and collations.")

            if TABLES["monthly"] in tables and (TABLES["classes"] not in tables or TABLES["fees"] not in tables):
                blockers.append("Monthly fee table exists but its class/fee parents are missing; backfill cannot be inspected.")
            source_schema_complete = all(
                required_columns[table].issubset(available_columns[table])
                for table in (TABLES["classes"], TABLES["fees"])
            )
            if TABLES["monthly"] in tables and TABLES["classes"] in tables and TABLES["fees"] in tables and source_schema_complete:
                if not target_states[0][2]:
                    blockers.append(
                        "Monthly fee table exists while 0004 is unrecorded; possible partial application."
                    )
                cursor.execute(
                    "SELECT COLUMN_NAME FROM INFORMATION_SCHEMA.COLUMNS "
                    "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
                    [database_name, TABLES["monthly"]],
                )
                monthly_columns = {row[0] for row in cursor.fetchall()}
                needed = {
                    "id", "class_id", "effective_from", "class_fee_structure_id",
                    "school_fee_structure_id", "other_fee_structure_id",
                }
                if not needed.issubset(monthly_columns):
                    blockers.append(
                        "Monthly fee table has an incomplete schema; cannot safely inspect backfill candidates."
                    )
                else:
                    has_monthly_fk = "monthly_fee_structure_id" in monthly_columns
                    monthly_expr = "p.monthly_fee_structure_id" if has_monthly_fk else "NULL"
                    cursor.execute(
                        "SELECT p.id, p.effective_from, p.currency, p.is_active, c.name, p.class_fee_structure_id, "
                        "cf.default_amount, p.school_fee_structure_id, sf.default_amount, "
                        "p.other_fee_structure_id, ofee.default_amount, " + monthly_expr + " "
                        "FROM studently_monthly_fee_structures p "
                        "LEFT JOIN studently_classes c ON c.id = p.class_id "
                        "LEFT JOIN studently_fee_structures cf ON cf.id = p.class_fee_structure_id "
                        "LEFT JOIN studently_fee_structures sf ON sf.id = p.school_fee_structure_id "
                        "LEFT JOIN studently_fee_structures ofee ON ofee.id = p.other_fee_structure_id",
                    )
                    plan_rows = cursor.fetchall()
                    fee_name_limit = columns.get((TABLES["fees"], "name"), (None, None, 100))[2] or 100
                    fee_amount_meta = columns.get((TABLES["fees"], "default_amount"), (None, None, None, 10, 2))
                    precision, scale = fee_amount_meta[3], fee_amount_meta[4]
                    max_amount = Decimal(10 ** (precision - scale)) - Decimal(1).scaleb(-scale) if precision and scale is not None else Decimal("99999999.99")
                    migration = importlib.import_module(
                        "apps.finances.migrations.0005_remove_feestructure_chk_fee_category_and_more"
                    )
                    backfill_risks = []
                    candidates = 0
                    generated_code_owners = {}
                    for row in plan_rows:
                        (plan_id, effective_from, plan_currency, plan_active, classroom_name, class_id, class_amount,
                         school_id, school_amount, other_id, other_amount, monthly_id) = row
                        if monthly_id:
                            continue
                        candidates += 1
                        if not classroom_name:
                            backfill_risks.append(f"Plan {plan_id}: referenced classroom is missing.")
                            continue
                        if not class_id or not school_id:
                            backfill_risks.append(
                                f"Plan {plan_id}: Class Fee and School Fee references are both required."
                            )
                            continue
                        missing_fees = [str(fee_id) for fee_id, amount in (
                            (class_id, class_amount), (school_id, school_amount), (other_id, other_amount)
                        ) if fee_id and amount is None]
                        if missing_fees:
                            backfill_risks.append(
                                f"Plan {plan_id}: referenced fee rows are missing: {', '.join(missing_fees)}."
                            )
                            continue
                        total = sum((Decimal(amount or 0) for amount in (class_amount, school_amount, other_amount)), Decimal("0.00"))
                        try:
                            migration.validate_monthly_fee_total(plan_id, total)
                        except migration.MonthlyFeeBackfillError as exc:
                            backfill_risks.append(str(exc))
                        generated_name = migration.generated_monthly_fee_name(classroom_name, effective_from, plan_id)
                        checks.append(
                            f"Plan {plan_id}: class={class_amount}, school={school_amount}, "
                            f"other={other_amount or Decimal('0.00')}, total={total}, "
                            f"generated_name_chars={len(generated_name)}."
                        )
                        if len(generated_name) > min(100, int(fee_name_limit)):
                            backfill_risks.append(
                                f"Plan {plan_id}: generated name length {len(generated_name)} exceeds "
                                f"the database name limit {min(100, int(fee_name_limit))}."
                            )
                        if total > max_amount:
                            backfill_risks.append(
                                f"Plan {plan_id}: total {total} exceeds the existing database DECIMAL "
                                f"limit {max_amount}."
                            )
                        generated_code = f"MFS{str(plan_id).replace('-', '')[:20]}M"
                        previous_plan = generated_code_owners.get(generated_code)
                        if previous_plan is not None:
                            backfill_risks.append(
                                f"Plans {previous_plan} and {plan_id} produce duplicate code {generated_code}."
                            )
                        else:
                            generated_code_owners[generated_code] = plan_id
                        cursor.execute(
                            "SELECT id, name, fee_category, default_amount, currency, billing_frequency, is_active "
                            "FROM studently_fee_structures WHERE code = %s",
                            [generated_code],
                        )
                        collision = cursor.fetchone()
                        if collision and (
                            collision[2] != "Monthly Fee"
                            or Decimal(collision[3]) != total
                            or collision[4] != plan_currency
                            or collision[5] != "Monthly"
                            or bool(collision[6]) != bool(plan_active)
                            or collision[1] != generated_name
                        ):
                            backfill_risks.append(
                                f"Plan {plan_id}: generated code {generated_code} already exists with different data."
                            )
                    checks.append(f"Existing monthly fee plans inspected: {len(plan_rows)}; backfill candidates: {candidates}.")
                    if backfill_risks:
                        blockers.extend(backfill_risks)
                    else:
                        checks.append("No current monthly-plan backfill amount/name/code conflicts found.")
            elif TABLES["monthly"] not in tables:
                checks.append("Monthly fee table is absent; 0004 will create it and 0005 has no plan rows to backfill.")

            cursor.execute(
                "SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND CONSTRAINT_TYPE = 'CHECK'",
                [database_name, TABLES["fees"]],
            )
            fee_checks = {row[0] for row in cursor.fetchall()}
            if ("finances", TARGET_MIGRATIONS[1][1]) not in applied and "chk_fee_category" not in fee_checks:
                blockers.append("Expected FeeStructure CHECK chk_fee_category is missing before 0005.")

            cursor.execute(
                "SELECT CONSTRAINT_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND CONSTRAINT_TYPE = 'CHECK'",
                [database_name, TABLES["payments"]],
            )
            payment_checks = {row[0] for row in cursor.fetchall()}
            if ("finances", TARGET_MIGRATIONS[2][1]) not in applied and "chk_payment_fee_category" not in payment_checks:
                blockers.append("Expected payment CHECK chk_payment_fee_category is missing before 0006.")

            cursor.execute(
                "SELECT CONSTRAINT_NAME, TABLE_NAME FROM INFORMATION_SCHEMA.TABLE_CONSTRAINTS "
                "WHERE TABLE_SCHEMA = %s AND CONSTRAINT_TYPE = 'CHECK' "
                "AND CONSTRAINT_NAME IN (%s, %s)",
                [database_name, "chk_fee_category", "chk_payment_fee_category"],
            )
            check_names = cursor.fetchall()
            target_tables_by_name = {
                "chk_fee_category": TABLES["fees"],
                "chk_payment_fee_category": TABLES["payments"],
            }
            for constraint_name, table_name in check_names:
                if table_name != target_tables_by_name[constraint_name]:
                    blockers.append(
                        f"CHECK name {constraint_name} is already used by {table_name}; MySQL schema-wide "
                        "constraint naming may block re-adding it."
                    )

            cursor.execute(
                "SELECT TRIGGER_NAME, EVENT_MANIPULATION, ACTION_TIMING, ACTION_STATEMENT "
                "FROM INFORMATION_SCHEMA.TRIGGERS WHERE TRIGGER_SCHEMA = %s AND EVENT_OBJECT_TABLE = %s",
                [database_name, TABLES["payments"]],
            )
            trigger_rows = cursor.fetchall()
            triggers = {(name, event.upper(), timing.upper()): statement for name, event, timing, statement in trigger_rows}
            missing_triggers = REQUIRED_PAYMENT_TRIGGERS - set(triggers)
            if missing_triggers:
                blockers.append(
                    "Missing payment immutability triggers: " + ", ".join(
                        f"{name} ({timing} {event})" for name, event, timing in sorted(missing_triggers)
                    )
                )
            for trigger_key in REQUIRED_PAYMENT_TRIGGERS & set(triggers):
                if "SIGNAL" not in str(triggers[trigger_key]).upper():
                    blockers.append(f"Payment trigger {trigger_key[0]} does not contain the expected SIGNAL guard.")
            checks.append(
                "MySQL payment immutability triggers inspected: " +
                (", ".join(sorted(key[0] for key in triggers)) if triggers else "none") +
                "; SQLite-only no-replace trigger is not expected on MySQL."
            )

        self.stdout.write("Read-only finance migration preflight")
        for check in checks:
            self.stdout.write(f"PASS/INFO: {check}")
        if blockers:
            self.stdout.write("READINESS: NOT READY")
            for blocker in blockers:
                self.stderr.write(f"BLOCKER: {blocker}")
            raise CommandError(f"{len(blockers)} blocker(s) found. No migrations or writes were performed.")
        self.stdout.write("READINESS: READY for separate migration approval.")
