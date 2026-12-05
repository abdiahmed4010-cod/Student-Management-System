"""
Safe Database Backup, Integrity Verification & Isolated Fixture Restore Utilities
(Phase 2 / DEP-11).

Security guarantees:
- Refuses to write backups into public, static, media, dist, or source directories.
- Never includes .env files, SECRET_KEY, or credentials in backup archives or argv.
- Uses atomic temp-file staging and unconditional temp cleanup on success or failure.
- Enforces restricted 0600 file permissions where supported by the OS.
- Produces SHA-256 integrity manifests and rejects corrupted/tampered/empty archives.
- Redacts any credential patterns from diagnostic failure results.
- SQLite fixture helpers strictly refuse to touch backend/db.sqlite3 and are clearly
  scoped to isolated temporary test fixtures (never claiming MySQL 8 equivalence).
"""

from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import gzip
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile

from django.conf import settings

from config.api_security import redact_sensitive_text

logger = logging.getLogger("studently.backup")

_SAFE_STEM_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,80}$")


class BackupSecurityError(ValueError):
    """Raised when backup destination, archive integrity, or safety invariants fail."""


@dataclass(frozen=True)
class BackupResult:
    success: bool
    archive_path: str | None
    manifest_path: str | None
    sha256: str | None
    size_bytes: int
    error: str | None = None


def _is_within_or_equal(candidate: Path, parent: Path) -> bool:
    try:
        candidate.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _forbidden_backup_roots() -> tuple[Path, ...]:
    base_dir = Path(settings.BASE_DIR).resolve()
    project_root = base_dir.parent.resolve()
    roots = [
        (base_dir / "apps").resolve(),
        (base_dir / "config").resolve(),
        (project_root / "public").resolve(),
        (project_root / "dist").resolve(),
        (project_root / "assets").resolve(),
    ]
    for attr in ("STATIC_ROOT", "MEDIA_ROOT"):
        val = getattr(settings, attr, None)
        if val:
            roots.append(Path(val).resolve())
    return tuple(roots)


def validate_backup_destination(dest_dir: str | Path) -> Path:
    """Validates that backups are stored strictly outside public/static/media/source roots."""
    if not dest_dir:
        raise BackupSecurityError("Backup destination directory is required.")
    resolved = Path(dest_dir).resolve()
    for forbidden in _forbidden_backup_roots():
        if _is_within_or_equal(resolved, forbidden) or _is_within_or_equal(forbidden, resolved):
            raise BackupSecurityError(
                "Backup destination cannot be inside public web, static, media, or application source directories."
            )
    return resolved


def validate_archive_stem(stem: str) -> str:
    if not isinstance(stem, str) or not _SAFE_STEM_RE.fullmatch(stem.strip()) or ".." in stem:
        raise BackupSecurityError("Invalid backup archive name.")
    return stem.strip()


def _is_posix() -> bool:
    return os.name != "nt"


def _apply_restricted_mode(path: str | Path, mode: int) -> None:
    if _is_posix():
        os.chmod(path, mode)


def _escape_mysql_option_value(value: str) -> str:
    """
    Escapes a value for safe inclusion in a MySQL option file (`--defaults-extra-file`).
    Rejects NUL bytes and raw line breaks so option-file section injection is impossible.
    """
    if not isinstance(value, str):
        raise BackupSecurityError("MySQL option value must be a string.")
    if "\x00" in value or "\n" in value or "\r" in value:
        raise BackupSecurityError("MySQL option value cannot contain null bytes or line breaks.")
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\t", "\\t")
    return f'"{escaped}"'


@contextmanager
def temporary_mysql_defaults_file(
    *,
    user: str | None = None,
    password: str | None = None,
    host: str | None = None,
    port: int | str | None = None,
    from_env: bool = False,
    temp_dir: str | Path | None = None,
):
    """
    Creates a restricted temporary MySQL `--defaults-extra-file` (`[client]` section)
    for use with `build_mysql_dump_plan()`, enforces `0600` permissions on POSIX, never
    logs credentials or file contents, and guarantees secure cleanup in `finally`.

    Intended usage:
        with temporary_mysql_defaults_file(from_env=True) as cnf_path:
            cmd = build_mysql_dump_plan(
                db_name=os.environ["DB_NAME"],
                db_host=os.environ["DB_HOST"],
                db_port=os.environ.get("DB_PORT", 3306),
                defaults_extra_file=cnf_path,
            )
    """
    resolved_user = user if user is not None else (os.getenv("DB_USER", "").strip() if from_env else "")
    resolved_password = password if password is not None else (os.getenv("DB_PASSWORD", "") if from_env else "")
    resolved_host = host if host is not None else (os.getenv("DB_HOST", "").strip() if from_env else None)
    resolved_port = port if port is not None else (os.getenv("DB_PORT", "").strip() if from_env else None)

    if not resolved_user or not resolved_password:
        raise BackupSecurityError("MySQL credentials require non-empty user and password.")

    lines = [
        "[client]",
        f"user={_escape_mysql_option_value(resolved_user)}",
        f"password={_escape_mysql_option_value(resolved_password)}",
    ]
    if resolved_host:
        lines.append(f"host={_escape_mysql_option_value(str(resolved_host))}")
    if resolved_port is not None and str(resolved_port).strip():
        try:
            port_int = int(resolved_port)
        except ValueError as exc:
            raise BackupSecurityError("MySQL port must be an integer between 1 and 65535.") from exc
        if not 1 <= port_int <= 65535:
            raise BackupSecurityError("MySQL port must be an integer between 1 and 65535.")
        lines.append(f"port={port_int}")

    dir_arg = None
    if temp_dir is not None:
        safe_tmp_dir = validate_backup_destination(temp_dir)
        safe_tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            _apply_restricted_mode(safe_tmp_dir, 0o700)
        except OSError:
            pass
        dir_arg = str(safe_tmp_dir)

    tmp_path = None
    fd = None
    try:
        fd, tmp_path = tempfile.mkstemp(prefix=".mysql_creds_", suffix=".cnf", dir=dir_arg)
        _apply_restricted_mode(tmp_path, 0o600)
        payload = ("\n".join(lines) + "\n").encode("utf-8")
        with os.fdopen(fd, "wb") as handle:
            fd = None
            handle.write(payload)
            handle.flush()
        yield Path(tmp_path)
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
        if tmp_path and os.path.exists(tmp_path):
            try:
                size = os.path.getsize(tmp_path)
                if size > 0:
                    with open(tmp_path, "r+b") as scrub:
                        scrub.write(b"\x00" * size)
                        scrub.flush()
            except OSError:
                pass
            try:
                os.unlink(tmp_path)
            except OSError:
                pass


def build_mysql_dump_plan(
    *,
    db_name: str,
    db_host: str,
    db_port: int | str = 3306,
    defaults_extra_file: str | Path,
    schema_only: bool = False,
) -> list[str]:
    """
    Constructs a safe MySQL 8 `mysqldump` argument vector.
    Credentials are NEVER passed on argv; pass the Path yielded by
    `temporary_mysql_defaults_file(...)` as `defaults_extra_file`.
    """
    if not db_name or not db_host or not defaults_extra_file:
        raise BackupSecurityError("MySQL dump plan requires db_name, db_host, and defaults_extra_file.")
    cmd = [
        "mysqldump",
        f"--defaults-extra-file={str(defaults_extra_file)}",
        f"--host={db_host}",
        f"--port={int(db_port)}",
        "--single-transaction",
        "--routines",
        "--triggers",
        "--hex-blob",
        "--default-character-set=utf8mb4",
        "--set-gtid-purged=OFF",
    ]
    if schema_only:
        cmd.append("--no-data")
    cmd.append(db_name)
    return cmd


def create_verified_backup_archive(
    payload_bytes: bytes,
    dest_dir: str | Path,
    archive_stem: str,
    *,
    engine_label: str = "mysql8",
    schema_only: bool = False,
) -> BackupResult:
    """
    Compresses backup bytes into a `.sql.gz` archive with an accompanying `.sha256.json`
    integrity manifest using atomic temporary files, rollback on manifest publication failure,
    and strict permission hardening.
    """
    if not payload_bytes:
        return BackupResult(
            success=False,
            archive_path=None,
            manifest_path=None,
            sha256=None,
            size_bytes=0,
            error="Backup payload is empty.",
        )

    try:
        safe_dir = validate_backup_destination(dest_dir)
        safe_stem = validate_archive_stem(archive_stem)
        safe_dir.mkdir(parents=True, exist_ok=True)
        try:
            if os.name != "nt":
                os.chmod(safe_dir, 0o700)
        except OSError:
            pass

        archive_path = (safe_dir / f"{safe_stem}.sql.gz").resolve()
        manifest_path = (safe_dir / f"{safe_stem}.sha256.json").resolve()

        tmp_archive = None
        tmp_manifest = None
        prev_archive_backup = None
        archive_replaced = False
        try:
            fd_arc, tmp_archive = tempfile.mkstemp(prefix=".bak_", suffix=".tmp", dir=str(safe_dir))
            with os.fdopen(fd_arc, "wb") as raw_out:
                with gzip.GzipFile(filename="", mode="wb", fileobj=raw_out, mtime=0) as gz:
                    gz.write(payload_bytes)

            compressed_bytes = Path(tmp_archive).read_bytes()
            digest = hashlib.sha256(compressed_bytes).hexdigest()

            manifest = {
                "archive": archive_path.name,
                "sha256": digest,
                "size_bytes": len(compressed_bytes),
                "uncompressed_bytes": len(payload_bytes),
                "engine": engine_label,
                "schema_only": bool(schema_only),
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            fd_man, tmp_manifest = tempfile.mkstemp(prefix=".man_", suffix=".tmp", dir=str(safe_dir))
            with os.fdopen(fd_man, "w", encoding="utf-8") as mf:
                json.dump(manifest, mf, indent=2)

            if os.name != "nt":
                os.chmod(tmp_archive, 0o600)
                os.chmod(tmp_manifest, 0o600)

            # Preserve any existing archive before replacing so rollback restores prior valid state
            if archive_path.is_file():
                fd_prev, prev_archive_backup = tempfile.mkstemp(
                    prefix=".prev_bak_", suffix=".tmp", dir=str(safe_dir)
                )
                os.close(fd_prev)
                if os.name != "nt":
                    os.chmod(prev_archive_backup, 0o600)
                shutil.copy2(archive_path, prev_archive_backup)

            os.replace(tmp_archive, archive_path)
            tmp_archive = None
            archive_replaced = True

            try:
                os.replace(tmp_manifest, manifest_path)
                tmp_manifest = None
            except Exception:
                # Roll back archive publication so no incomplete archive/manifest pair is left behind
                if archive_replaced:
                    if prev_archive_backup and os.path.exists(prev_archive_backup):
                        os.replace(prev_archive_backup, archive_path)
                        prev_archive_backup = None
                    elif archive_path.exists():
                        try:
                            os.unlink(archive_path)
                        except OSError:
                            pass
                raise
        finally:
            for leftover in (tmp_archive, tmp_manifest, prev_archive_backup):
                if leftover and os.path.exists(leftover):
                    try:
                        os.unlink(leftover)
                    except OSError:
                        pass

        logger.info(
            "Created verified backup archive",
            extra={
                "event": "backup_archive_created",
                "archive": archive_path.name,
                "size_bytes": len(compressed_bytes),
                "engine": engine_label,
                "schema_only": bool(schema_only),
            },
        )
        return BackupResult(
            success=True,
            archive_path=str(archive_path),
            manifest_path=str(manifest_path),
            sha256=digest,
            size_bytes=len(compressed_bytes),
        )
    except Exception as exc:
        safe_msg = redact_sensitive_text(str(exc))
        logger.error(
            "Backup archive creation failed: %s",
            safe_msg,
            extra={"event": "backup_archive_failed", "error_type": exc.__class__.__name__},
        )
        return BackupResult(
            success=False,
            archive_path=None,
            manifest_path=None,
            sha256=None,
            size_bytes=0,
            error=safe_msg,
        )


def verify_backup_archive(archive_path: str | Path, manifest_path: str | Path | None = None) -> tuple[bool, str]:
    """
    Verifies backup archive presence, manifest filename/size consistency, SHA-256 digest
    against manifest, and valid non-empty gzip SQL decompression.
    Returns (is_valid, diagnostic_message).
    """
    try:
        arc = Path(archive_path).resolve()
        if not arc.is_file():
            return False, "Backup archive file does not exist."

        man = (
            Path(manifest_path).resolve()
            if manifest_path
            else arc.with_name(arc.name.replace(".sql.gz", ".sha256.json"))
        )
        if not man.is_file():
            return False, "Backup integrity manifest is missing."

        manifest_data = json.loads(man.read_text(encoding="utf-8"))
        expected_sha = manifest_data.get("sha256")
        if not expected_sha or not isinstance(expected_sha, str):
            return False, "Backup integrity manifest is malformed."

        raw = arc.read_bytes()
        if not raw:
            return False, "Backup archive is empty."

        actual_sha = hashlib.sha256(raw).hexdigest()
        if actual_sha != expected_sha:
            return False, "Backup SHA-256 integrity check failed (archive corrupted or tampered)."

        declared_size = manifest_data.get("size_bytes")
        if declared_size is not None and int(declared_size) != len(raw):
            return False, "Backup archive size does not match integrity manifest."

        with gzip.open(arc, "rb") as gz:
            decompressed = gz.read()
        if not decompressed or not decompressed.strip():
            return False, "Decompressed backup payload is empty."

        return True, "Backup archive integrity verified."
    except (OSError, gzip.BadGzipFile, json.JSONDecodeError, ValueError) as exc:
        return False, f"Invalid backup archive: {redact_sensitive_text(str(exc))}"


def _assert_not_repository_sqlite_db(db_path: Path) -> None:
    repo_db = (Path(settings.BASE_DIR) / "db.sqlite3").resolve()
    if db_path.resolve() == repo_db:
        raise BackupSecurityError("Refusing to operate on backend/db.sqlite3 during isolated backup/restore.")


def backup_sqlite_fixture_database(
    source_db_path: str | Path,
    dest_dir: str | Path,
    archive_stem: str,
) -> BackupResult:
    """
    Creates a verified `.sql.gz` dump of an ISOLATED temporary SQLite test fixture.
    Explicitly refuses to touch backend/db.sqlite3 and does NOT represent MySQL 8 testing.
    """
    src = Path(source_db_path).resolve()
    _assert_not_repository_sqlite_db(src)
    if not src.is_file():
        return BackupResult(
            success=False,
            archive_path=None,
            manifest_path=None,
            sha256=None,
            size_bytes=0,
            error="Isolated source SQLite fixture does not exist.",
        )

    conn = sqlite3.connect(str(src))
    try:
        sql_dump = "\n".join(conn.iterdump()).encode("utf-8")
    finally:
        conn.close()

    return create_verified_backup_archive(
        sql_dump,
        dest_dir,
        archive_stem,
        engine_label="sqlite_isolated_fixture",
        schema_only=False,
    )


def restore_sqlite_fixture_database(
    archive_path: str | Path,
    target_db_path: str | Path,
    manifest_path: str | Path | None = None,
) -> tuple[bool, str]:
    """
    Verifies and restores a `.sql.gz` archive into a fresh ISOLATED temporary SQLite database.
    Refuses to target backend/db.sqlite3 and always cleans up temporary staging files.
    """
    target = Path(target_db_path).resolve()
    _assert_not_repository_sqlite_db(target)

    ok, msg = verify_backup_archive(archive_path, manifest_path=manifest_path)
    if not ok:
        return False, msg

    tmp_db = None
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_db = tempfile.mkstemp(prefix=".restore_", suffix=".sqlite3", dir=str(target.parent))
        os.close(fd)

        with gzip.open(Path(archive_path).resolve(), "rb") as gz:
            sql_script = gz.read().decode("utf-8")

        conn = sqlite3.connect(tmp_db)
        try:
            conn.executescript(sql_script)
            integrity = conn.execute("PRAGMA integrity_check;").fetchone()
            if not integrity or integrity[0] != "ok":
                return False, "Restored database failed SQLite integrity_check."
        finally:
            conn.close()

        os.replace(tmp_db, target)
        tmp_db = None
        return True, "Isolated fixture restore succeeded and passed integrity verification."
    except Exception as exc:
        return False, f"Restore failed: {redact_sensitive_text(str(exc))}"
    finally:
        if tmp_db and os.path.exists(tmp_db):
            try:
                os.unlink(tmp_db)
            except OSError:
                pass
