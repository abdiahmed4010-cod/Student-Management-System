# Finance migrations 0004–0006 safety notes

These notes apply to the MySQL staging rollout. The migrations do not delete or
rewrite invoice, invoice-item, payment, receipt, student, or UUID records.

## Before rollout

Run the read-only preflight against the intended MySQL database:

```powershell
python manage.py preflight_finance_migrations --database default
```

The command issues only `SELECT` queries. It checks the migration ledger and
prerequisites, the expected baseline tables/constraints, InnoDB and UUID-column
compatibility, existing monthly-plan values and generated-name bounds, code
collisions, and the two MySQL payment immutability triggers. A pending
`students.0002_studentadmissionsequence` is reported as a blocker because
`finances.0006` depends on it and it creates
`studently_student_admission_sequences`.

The 0005 data operation computes all candidate totals and validates their exact
scale and `Decimal(10,2)` range before inserting any snapshot. Generated names
retain a class-name prefix and include the billing month and full plan UUID,
while staying within the 100-character destination limit. Existing generated
codes are reused only when their stored data matches; conflicting codes fail
with the affected plan ID. The operation is atomic on transactional InnoDB
tables. Existing component fee rows remain present, and invoice/payment tables
are not updated by the backfill.

## MySQL behavior and recovery

MySQL DDL implicitly commits. Django cannot roll back the whole migration file
on MySQL if the process stops between DDL operations. Do not blindly rerun and
do not use `--fake` after an interruption.

- **Stopped after 0004 created the table but before it was recorded:** inspect
  `django_migrations` and `SHOW CREATE TABLE studently_monthly_fee_structures`.
  Compare every column, foreign key, index, and constraint with 0004. Have the
  database owner decide whether to complete the missing schema operations or
  restore from the approved backup; reconcile Django's migration ledger only
  after verifying the actual schema.
- **Stopped after 0005 removed `chk_fee_category`:** inspect the FeeStructure
  check constraint, added nullable FK, nullable legacy FKs, and fee backfill.
  If the check is missing, do not proceed to 0006 until the expected constraint
  and schema state are restored or the migration is deliberately completed.
- **Stopped after 0006 removed `chk_payment_fee_category`:** inspect the
  StudentPayment check constraint and both MySQL immutability triggers. Restore
  the broadened check and verify the triggers before recording completion;
  0006's SQLite-only trigger function will not repair MySQL.
- **Stopped before Django recorded a target migration:** compare the migration
  row and complete live schema. DDL may have committed even though the ledger
  row is absent. Resume only from a reviewed, operation-by-operation recovery
  plan based on that inspection.
- **Stopped during 0005 data backfill:** check both each plan's
  `monthly_fee_structure_id` and the deterministic generated code
  (`MFS` + first 20 UUID hex digits + `M`). The backfill is transactional on
  InnoDB and validates matching existing rows, but first verify the engine and
  transaction outcome before retrying.

Migration 0006 contains SQLite-only trigger recreation SQL. It is guarded by a
SQLite vendor check and does not execute on MySQL. MySQL relies on the existing
`trg_studently_payments_no_update` and
`trg_studently_payments_no_delete` triggers from the earlier finance
migrations; verify both before and after the schema change. The SQLite-only
`no_replace` trigger is not expected on MySQL.

## Reverse migration warning

Reversing 0005 after the application has created single-fee plans can drop
their `monthly_fee_structure` foreign-key column without rebuilding legacy
component references. The generated Monthly Fee `FeeStructure` rows remain, but
the plan-to-fee links are lost and those plans no longer expose their configured
amount. Treat reversal after single-fee plans exist as unsafe unless a separate,
reviewed data-preserving rollback is prepared. Do not reverse this migration as
routine recovery.
