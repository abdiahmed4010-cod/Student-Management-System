# AL-IMAAMA — Operational Hardening Runbook (DEP-11)
## Structured Logging, Media Serving, MySQL 8 Backup/Recovery & Django Admin Security

This runbook documents the operational configuration and deployment requirements for
**MADARASATUL AL-IMAAM (AL-IMAAMA)** introduced in Phase 2 / DEP-11.

---

## 1. Logging Architecture, Rotation & Retention

### Application Behavior
- All configured loggers (`studently.api`, `studently.security`, `studently.media`, `studently.backup`, `django.request`, `django.security`) attach `config.api_security.SensitiveDataFilter` and set `propagate = False` to prevent duplicate log emission.
- Redaction covers passwords, JWT access/refresh tokens, Bearer Authorization headers, cookies (`Cookie`, `Set-Cookie`, `alimaama_refresh_token`), `SECRET_KEY`, signing keys, MySQL/DB credentials & URIs, and nested `dict`/`list`/`tuple` structured arguments and `extra` fields.
- Production mode (`DJANGO_ENV=production`, `DJANGO_DEBUG=False`) defaults to `DJANGO_LOG_FORMAT=json` and `DJANGO_LOG_LEVEL=WARNING`, and returns generic HTTP 500 JSON responses without tracebacks.

### Rotation & Retention Assumptions
- **Default (`DJANGO_LOG_TO_FILE=False`)**: Logs emit to `stdout`/`stderr` so the host platform (`systemd`/`journald`, Docker/Kubernetes log drivers, or cloud log aggregation) owns rotation, compression, and retention without conflicting local file rotation.
- **Opt-in Local File Rotation (`DJANGO_LOG_TO_FILE=True`)**: Uses `SafeRotatingFileHandler` with:
  - `DJANGO_LOG_DIR` strictly outside `STATIC_ROOT`, `MEDIA_ROOT`, `public/`, `dist/`, `assets/`, `apps/`, and `config/` (e.g. `/var/log/alimaama`).
  - `DJANGO_LOG_MAX_BYTES=10485760` (10 MB per file) and `DJANGO_LOG_BACKUP_COUNT=10` (maximum ~110 MB local disk footprint).
  - POSIX file permissions restricted to `0600` (directory `0750`), owned by the dedicated app service account.
- **Operational Retention Assumption**: Retain aggregated security/audit logs for **90 days** in central log storage (adjust per institutional policy) and enforce access control restricted to operations/security administrators.

---

## 2. Production Media Storage & Web Server Configuration

### Data Classification
| Category | Storage Root | Classification | Allowed Extensions |
|---|---|---|---|
| `public_media` | `DJANGO_MEDIA_ROOT` | Public | `.png`, `.jpg`, `.jpeg`, `.webp` |
| `private_documents` | `DJANGO_PRIVATE_MEDIA_ROOT` | Private (RBAC required) | `.png`, `.jpg`, `.jpeg`, `.webp`, `.pdf`, `.csv`, `.xlsx` |
| `certificates` | `DJANGO_PRIVATE_MEDIA_ROOT` | Private (RBAC required) | `.pdf`, `.png`, `.jpg`, `.jpeg` |
| `attachments` | `DJANGO_PRIVATE_MEDIA_ROOT` | Private (RBAC required) | `.png`, `.jpg`, `.jpeg`, `.webp`, `.pdf`, `.csv`, `.xlsx`, `.txt` |

### Required Production Web Server (Nginx) Rules
Django development media serving is **never** enabled in production. Configure Nginx/Apache as follows:

```nginx
# 1. Public media only — never execute scripts, force nosniff, block HTML/SVG
location /media/ {
    alias /var/lib/alimaama/media/;
    add_header X-Content-Type-Options "nosniff" always;
    add_header Content-Security-Policy "default-src 'none'; img-src 'self'; sandbox" always;
    location ~* \.(php|py|sh|pl|cgi|exe|js|html|htm|svg|svgz)$ {
        deny all;
        return 403;
    }
}

# 2. Private media — NEVER publicly accessible; serve only via authorized Django endpoint
# (or internal X-Accel-Redirect after Django RBAC validation)
location /private_media/ {
    internal;
    alias /var/lib/alimaama/private_media/;
}

# 3. Block accidental web exposure of backups, env files, or logs
location ~* /(\.env|backups|logs|private_media)/|\.(sql|gz|enc|bak|log|sqlite3)$ {
    deny all;
    return 404;
}
```

---

## 3. MySQL 8 Backup & Recovery Strategy

### Backup Policy & Assumptions
- **Database Engine**: MySQL 8 (InnoDB, `utf8mb4`).
- **Backup Types**:
  1. **Daily Full Logical Backup**: `mysqldump --defaults-extra-file=<0600 temp file> --single-transaction --routines --triggers --hex-blob --default-character-set=utf8mb4 --set-gtid-purged=OFF <DB_NAME>` piped through `gzip` + SHA-256 manifest.
  2. **Weekly Schema-Only Snapshot**: Same command with `--no-data` for rapid DDL drift verification.
- **Credential Handling**: Never pass `DB_PASSWORD` on CLI arguments (`-p<secret>` leaks via process list) and never include `.env` or `DJANGO_SECRET_KEY` inside database backups. Use a `0600` temporary `--defaults-extra-file` populated from environment variables and removed unconditionally after dump completion.
- **Encryption at Rest**: Encrypt compressed `.sql.gz` archives before off-site transfer using `age` or `gpg --batch --encrypt` (or KMS-managed bucket encryption on object storage). Delete unencrypted local staging files immediately upon encrypted upload confirmation.
- **Storage & Permissions**: Store local backups outside all web/repo paths (e.g., `/var/backups/alimaama`, directory `0700`, files `0600`). Replicate encrypted archives to an off-site bucket/region with immutable/versioned retention.
- **Retention Assumption**: Keep **30 daily** backups + **12 monthly** backups (confirm with school leadership before production go-live).
- **Failure Alerting**: Exit non-zero on dump, compression, encryption, or checksum mismatch and send an alert (email/webhook) containing only sanitized diagnostic metadata (never credentials or row data).

### Step-by-Step Database Recovery Procedure
1. **Acquire & Verify Backup**:
   - Download the encrypted archive and its `.sha256.json` manifest into an isolated `0700` staging directory.
   - Decrypt archive, then verify SHA-256 checksum and gzip integrity using `config.backup_security.verify_backup_archive()`. Abort immediately if verification fails.
2. **Stage Restore into Isolated Target Database First**:
   - Create a clean MySQL 8 staging database (`CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci`).
   - Restore via `gzip -dc <archive>.sql.gz | mysql --defaults-extra-file=<0600 file> <staging_db>`.
3. **Application & Schema Compatibility Checks**:
   - Run `python manage.py check --deploy` and `python manage.py migrate --check` against the restored staging database.
   - Verify row counts and invariants: singleton `studently_system_settings` (`id=1`), active `AcademicYear` uniqueness, `studently_student_payments` immutability triggers (`finances.0002`/`0003`), and `studently_users` integrity.
4. **Controlled Cutover & Post-Restore Verification**:
   - Put application in maintenance mode, take a pre-cutover safety snapshot, restore or swap to the verified database, remove all temporary unencrypted dump files, and verify `/health/`, login, and read-only KPI queries.
5. **Failure Handling**:
   - If restoration or compatibility verification fails at any step, keep the pre-cutover database untouched, retain sanitized failure logs, and escalate before retrying with the previous verified archive.

---

## 4. Django Admin Operational Hardening

- **Configurable Route**: Set `DJANGO_ADMIN_URL` in production `.env` to a non-default operational path (e.g., `ops-portal-alimaama/`). Treat URL obfuscation as defense-in-depth only.
- **Access Requirements**:
  - Unauthenticated users are redirected to login.
  - Only active `ADMIN` accounts (`is_active=True`, `status='Active'`, `role='ADMIN'`) with explicit `is_staff=True` can enter Django Admin.
  - `TEACHER` accounts (even if `is_staff=True` were forced) and non-staff `ADMIN` accounts are denied unconditionally.
- **Model-Level RBAC & Immutability**:
  - Every registered model enforces authoritative STUDENTLY module permissions (`check_permission`).
  - `StudentPayment` is strictly append-only/immutable (add/change/delete disabled in Admin).
  - `AcademicYear` enforces lifecycle guards (blocks deleting current/referenced years, editing `COMPLETED` years, or unsetting `is_current` without replacement).
  - `OutstandingToken` and `BlacklistedToken` are superuser-only read-only audit views with raw JWT `token` strings excluded.
  - Bulk `delete_selected` is disabled across sensitive financial, authentication, and historical academic models.
