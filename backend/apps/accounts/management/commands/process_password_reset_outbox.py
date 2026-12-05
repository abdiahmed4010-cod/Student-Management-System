"""
Management command to process pending PasswordResetOutbox emails (DEP-15 / DEP-17).

Usage:
- Single pass (cron / tests):
    python manage.py process_password_reset_outbox --once
- Continuous worker (systemd / supervisor / container sidecar):
    python manage.py process_password_reset_outbox --interval 5 --batch-size 20

Resilience guarantees (DEP-17):
- Calls `django.db.close_old_connections()` between iterations to prevent stale
  MySQL connection timeouts (`MySQL server has gone away`).
- Catches transient `OperationalError` / `InterfaceError` in continuous mode with
  bounded exponential backoff, stopping cleanly with `CommandError` if failures
  exceed `--max-consecutive-errors` (never an infinite silent retry loop).
- Preserves accurate error propagation in `--once` mode and clean `KeyboardInterrupt`
  shutdown in continuous mode.
"""

import logging
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import InterfaceError, OperationalError, close_old_connections

from apps.accounts.password_reset_outbox import process_password_reset_outbox_batch

logger = logging.getLogger("studently.security")


class Command(BaseCommand):
    help = "Process pending password reset email outbox entries."

    def add_arguments(self, parser):
        parser.add_argument(
            "--once",
            action="store_true",
            help="Process a single batch of due outbox entries and exit.",
        )
        parser.add_argument(
            "--interval",
            type=int,
            default=5,
            help="Polling interval in seconds when running continuously (default: 5).",
        )
        parser.add_argument(
            "--batch-size",
            type=int,
            default=20,
            help="Maximum number of outbox entries to claim per batch (default: 20).",
        )
        parser.add_argument(
            "--max-consecutive-errors",
            type=int,
            default=5,
            help="Maximum consecutive transient DB errors before exiting continuous mode (default: 5).",
        )

    def handle(self, *args, **options):
        once = bool(options["once"])
        interval = max(1, int(options["interval"]))
        batch_size = max(1, min(200, int(options["batch_size"])))
        max_consecutive_errors = max(1, min(50, int(options["max_consecutive_errors"])))

        if once:
            close_old_connections()
            try:
                stats = process_password_reset_outbox_batch(batch_size=batch_size)
            except (OperationalError, InterfaceError) as exc:
                close_old_connections()
                err_name = type(exc).__name__
                logger.error(
                    "Password reset outbox --once failed due to database error (%s)",
                    err_name,
                )
                raise CommandError(
                    f"Password reset outbox processing failed due to database error ({err_name})."
                ) from exc
            finally:
                close_old_connections()

            self.stdout.write(
                f"processed={stats['processed']} sent={stats['sent']} "
                f"retried={stats['retried']} failed={stats['failed']} "
                f"expired={stats['expired']} reclaimed={stats.get('reclaimed', 0)}"
            )
            return

        self.stdout.write(
            f"Starting password reset outbox worker (interval={interval}s, "
            f"batch_size={batch_size}, max_consecutive_errors={max_consecutive_errors})..."
        )
        consecutive_errors = 0
        try:
            while True:
                close_old_connections()
                try:
                    stats = process_password_reset_outbox_batch(batch_size=batch_size)
                    consecutive_errors = 0
                    if stats["processed"] > 0 or stats.get("reclaimed", 0) > 0:
                        self.stdout.write(
                            f"processed={stats['processed']} sent={stats['sent']} "
                            f"retried={stats['retried']} failed={stats['failed']} "
                            f"expired={stats['expired']} reclaimed={stats.get('reclaimed', 0)}"
                        )
                    close_old_connections()
                    time.sleep(interval)
                except (OperationalError, InterfaceError) as exc:
                    close_old_connections()
                    consecutive_errors += 1
                    err_name = type(exc).__name__
                    logger.error(
                        "Password reset outbox worker transient DB error (%s); attempt %d/%d",
                        err_name,
                        consecutive_errors,
                        max_consecutive_errors,
                    )
                    if consecutive_errors >= max_consecutive_errors:
                        raise CommandError(
                            f"Outbox worker stopping after {consecutive_errors} consecutive "
                            f"database errors ({err_name})."
                        ) from exc
                    backoff = min(60, interval * (2 ** (consecutive_errors - 1)))
                    time.sleep(backoff)
        except KeyboardInterrupt:
            close_old_connections()
            self.stdout.write("Password reset outbox worker stopped.")
