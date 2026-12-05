"""
Centralized Media Upload Validation, Isolated Storage & Protected Serving (Phase 2 / DEP-11).

Security guarantees:
- Strict allowlist per media classification (public_media, private_documents, certificates, attachments).
- Magic-byte / structural content inspection (never trusts filenames or client MIME headers alone).
- Rejects executable/script/HTML/SVG files, double extensions, path traversal, empty files, and oversized uploads.
- Normalizes filenames with UUID prefixes to prevent collisions and unintended overwrites.
- Isolates PRIVATE_MEDIA_ROOT from MEDIA_ROOT and blocks any write into source/static/frontend directories.
- Serves private files only after server-side authorization with nosniff, sandbox CSP, and safe Content-Disposition.
"""

from dataclasses import dataclass
from io import BytesIO
import logging
import os
from pathlib import Path
import re
import tempfile
import uuid
import zipfile

from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404

logger = logging.getLogger("studently.media")

# Media categories & explicit data classification
MEDIA_CATEGORIES = {
    "public_media": {
        "classification": "PUBLIC",
        "allowed_extensions": frozenset({".png", ".jpg", ".jpeg", ".webp"}),
        "max_bytes": 2 * 1024 * 1024,
    },
    "private_documents": {
        "classification": "PRIVATE",
        "allowed_extensions": frozenset({".png", ".jpg", ".jpeg", ".webp", ".pdf", ".csv", ".xlsx"}),
        "max_bytes": 5 * 1024 * 1024,
    },
    "certificates": {
        "classification": "PRIVATE",
        "allowed_extensions": frozenset({".pdf", ".png", ".jpg", ".jpeg"}),
        "max_bytes": 5 * 1024 * 1024,
    },
    "attachments": {
        "classification": "PRIVATE",
        "allowed_extensions": frozenset({".png", ".jpg", ".jpeg", ".webp", ".pdf", ".csv", ".xlsx", ".txt"}),
        "max_bytes": 5 * 1024 * 1024,
    },
}

DANGEROUS_EXTENSIONS = frozenset(
    {
        "php", "php3", "php4", "php5", "phtml", "phar",
        "py", "pyc", "pyo", "pyw",
        "sh", "bash", "zsh", "bat", "cmd", "ps1", "vbs", "wsf",
        "exe", "dll", "so", "dylib", "msi", "com", "scr", "jar", "war",
        "js", "mjs", "cjs", "jsx", "ts", "tsx",
        "html", "htm", "xhtml", "shtml", "mhtml",
        "svg", "svgz", "xml", "xsl", "xslt",
        "jsp", "jspx", "asp", "aspx", "cgi", "pl", "rb",
        "htaccess", "htpasswd", "env", "ini", "sql", "sqlite", "sqlite3",
    }
)

CANONICAL_MIME_BY_EXT = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".pdf": "application/pdf",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}

COMPATIBLE_CLIENT_MIMES = {
    ".png": frozenset({"image/png", "application/octet-stream"}),
    ".jpg": frozenset({"image/jpeg", "image/jpg", "image/pjpeg", "application/octet-stream"}),
    ".jpeg": frozenset({"image/jpeg", "image/jpg", "image/pjpeg", "application/octet-stream"}),
    ".webp": frozenset({"image/webp", "application/octet-stream"}),
    ".pdf": frozenset({"application/pdf", "application/octet-stream"}),
    ".csv": frozenset({"text/csv", "application/csv", "text/plain", "application/vnd.ms-excel", "application/octet-stream"}),
    ".txt": frozenset({"text/plain", "application/octet-stream"}),
    ".xlsx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/zip",
            "application/octet-stream",
        }
    ),
}

_SAFE_STEM_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_SAFE_STORED_FILENAME_RE = re.compile(r"^[a-f0-9]{32}_[a-zA-Z0-9_-]{1,48}\.[a-z0-9]{2,5}$")
_ACTIVE_MARKUP_RE = re.compile(
    rb"(?is)(?:<!doctype\s+html|<html\b|<script\b|<svg\b|<\?php\b|<iframe\b|javascript:|on(?:load|error|click)\s*=)"
)
_WINDOWS_RESERVED_NAMES = frozenset(
    {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
)


@dataclass(frozen=True)
class ValidatedUpload:
    category: str
    classification: str
    original_name: str
    normalized_stem: str
    extension: str
    content_type: str
    size: int
    content: bytes


def _is_within_or_equal(candidate: Path, parent: Path) -> bool:
    try:
        candidate.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _forbidden_app_roots() -> tuple[Path, ...]:
    base_dir = Path(settings.BASE_DIR).resolve()
    project_root = base_dir.parent.resolve()
    roots = [
        (base_dir / "apps").resolve(),
        (base_dir / "config").resolve(),
        (project_root / "assets").resolve(),
        (project_root / "dist").resolve(),
        (project_root / "public").resolve(),
    ]
    static_root = getattr(settings, "STATIC_ROOT", None)
    if static_root:
        roots.append(Path(static_root).resolve())
    return tuple(roots)


def validate_filename_and_extension(filename: str, allowed_extensions: frozenset[str]) -> tuple[str, str]:
    """
    Validates uploaded filename against traversal, null/control bytes, dangerous
    double extensions, and category extension allowlist.
    Returns (safe_stem, lower_extension).
    """
    if not isinstance(filename, str) or not filename.strip():
        raise ValidationError("Uploaded file must have a valid filename.")

    raw = filename.strip()
    if "\x00" in raw or any(ord(ch) < 32 for ch in raw):
        raise ValidationError("Filename contains invalid control characters.")

    if "/" in raw or "\\" in raw or ".." in raw or ":" in raw:
        raise ValidationError("Invalid filename: path traversal characters are not permitted.")

    if raw.startswith(".") or raw.endswith("."):
        raise ValidationError("Invalid filename format.")

    parts = raw.split(".")
    if len(parts) < 2:
        raise ValidationError("Uploaded file must include a supported file extension.")

    # Inspect every dot-separated extension segment to defeat double-extension bypasses (e.g. shell.php.png)
    extension_segments = [seg.lower() for seg in parts[1:]]
    for seg in extension_segments:
        if not seg or seg in DANGEROUS_EXTENSIONS:
            raise ValidationError(f"Disallowed or dangerous file extension '.{seg}' is not permitted.")

    ext = f".{extension_segments[-1]}"
    if ext not in allowed_extensions:
        raise ValidationError(f"File extension '{ext}' is not allowed for this upload category.")

    raw_stem = parts[0]
    safe_stem = _SAFE_STEM_RE.sub("_", raw_stem).strip("_-")[:48] or "file"
    if safe_stem.lower() in _WINDOWS_RESERVED_NAMES:
        safe_stem = f"doc_{safe_stem}"

    return safe_stem, ext


def _inspect_xlsx_bytes(content: bytes) -> None:
    if not content.startswith(b"PK\x03\x04"):
        raise ValidationError("File content does not match a valid XLSX workbook.")
    try:
        with zipfile.ZipFile(BytesIO(content)) as zf:
            names = zf.namelist()
            if "[Content_Types].xml" not in names:
                raise ValidationError("Invalid XLSX archive structure.")
            total_uncompressed = 0
            for info in zf.infolist():
                member_name = info.filename
                if member_name.startswith(("/", "\\")) or ".." in Path(member_name).parts:
                    raise ValidationError("Unsafe archive entry detected inside XLSX file.")
                total_uncompressed += info.file_size
                if total_uncompressed > 50 * 1024 * 1024:
                    raise ValidationError("XLSX archive exceeds safe decompressed size limit.")
    except ValidationError:
        raise
    except Exception as exc:
        raise ValidationError("Malformed or unreadable XLSX workbook.") from exc


def inspect_file_content(content: bytes, ext: str, client_content_type: str = "") -> str:
    """
    Validates file content using magic bytes and structural inspection rather than
    trusting the filename or client-supplied Content-Type.
    Returns canonical verified MIME type.
    """
    if not content:
        raise ValidationError("Uploaded file is empty.")

    # Reject executable binary signatures unconditionally
    if content.startswith((b"\x7fELF", b"MZ", b"#!", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa")):
        raise ValidationError("Executable or script binary content is strictly prohibited.")

    head = content[:2048]
    if _ACTIVE_MARKUP_RE.search(head):
        raise ValidationError("Active HTML, SVG, or script content is strictly prohibited.")

    if ext == ".png":
        if len(content) < 24 or not content.startswith(b"\x89PNG\r\n\x1a\n") or content[12:16] != b"IHDR":
            raise ValidationError("File content is not a valid PNG image.")
    elif ext in {".jpg", ".jpeg"}:
        if len(content) < 4 or not content.startswith(b"\xff\xd8\xff"):
            raise ValidationError("File content is not a valid JPEG image.")
    elif ext == ".webp":
        if len(content) < 12 or content[:4] != b"RIFF" or content[8:12] != b"WEBP":
            raise ValidationError("File content is not a valid WEBP image.")
    elif ext == ".pdf":
        if not content.startswith(b"%PDF-") or b"%%EOF" not in content[-1024:]:
            raise ValidationError("File content is not a valid PDF document.")
    elif ext == ".xlsx":
        _inspect_xlsx_bytes(content)
    elif ext in {".csv", ".txt"}:
        if b"\x00" in content:
            raise ValidationError("Text/CSV file cannot contain binary null bytes.")
        try:
            content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValidationError("Text/CSV file must be valid UTF-8 encoded text.") from exc
    else:
        raise ValidationError(f"Unsupported file type '{ext}'.")

    # Reject explicit client MIME mismatch (e.g., text/html sent as .png)
    normalized_client_mime = (client_content_type or "").split(";")[0].strip().lower()
    if normalized_client_mime:
        compatible = COMPATIBLE_CLIENT_MIMES.get(ext, frozenset())
        if normalized_client_mime not in compatible:
            raise ValidationError(
                f"Uploaded MIME type '{normalized_client_mime}' does not match verified '{ext}' content."
            )

    return CANONICAL_MIME_BY_EXT[ext]


def validate_uploaded_file(uploaded_file, *, category: str = "private_documents") -> ValidatedUpload:
    """Performs full fail-closed validation on an uploaded Django file object."""
    if category not in MEDIA_CATEGORIES:
        raise ValidationError("Invalid media upload category.")
    if uploaded_file is None:
        raise ValidationError("No file was uploaded.")

    policy = MEDIA_CATEGORIES[category]
    max_bytes = min(
        int(getattr(settings, "MEDIA_MAX_UPLOAD_BYTES", 5 * 1024 * 1024)),
        policy["max_bytes"],
    )

    safe_stem, ext = validate_filename_and_extension(
        getattr(uploaded_file, "name", ""),
        policy["allowed_extensions"],
    )

    declared_size = getattr(uploaded_file, "size", None)
    if declared_size is not None and declared_size == 0:
        raise ValidationError("Uploaded file is empty.")
    if declared_size is not None and declared_size > max_bytes:
        raise ValidationError(f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes.")

    try:
        if hasattr(uploaded_file, "seek"):
            uploaded_file.seek(0)
        # Read at most max_bytes + 1 so oversized streams fail cleanly without exhausting memory
        content = uploaded_file.read(max_bytes + 1)
        if hasattr(uploaded_file, "seek"):
            uploaded_file.seek(0)
    except Exception as exc:
        raise ValidationError("Unable to read uploaded file.") from exc

    if not content:
        raise ValidationError("Uploaded file is empty.")
    if len(content) > max_bytes:
        raise ValidationError(f"Uploaded file exceeds maximum allowed size of {max_bytes} bytes.")

    canonical_mime = inspect_file_content(
        content,
        ext,
        client_content_type=getattr(uploaded_file, "content_type", "") or "",
    )

    return ValidatedUpload(
        category=category,
        classification=policy["classification"],
        original_name=getattr(uploaded_file, "name", ""),
        normalized_stem=safe_stem,
        extension=ext,
        content_type=canonical_mime,
        size=len(content),
        content=content,
    )


def _category_storage_root(category: str) -> Path:
    policy = MEDIA_CATEGORIES[category]
    if policy["classification"] == "PUBLIC":
        root = Path(settings.MEDIA_ROOT).resolve()
    else:
        root = Path(settings.PRIVATE_MEDIA_ROOT).resolve()

    for forbidden in _forbidden_app_roots():
        if _is_within_or_equal(root, forbidden) or _is_within_or_equal(forbidden, root):
            raise ValidationError("Refusing to write uploaded media into protected application directories.")
    return root


def safe_store_media_file(validated: ValidatedUpload) -> dict:
    """
    Stores a validated upload using a collision-proof UUID-prefixed normalized filename
    inside the isolated storage root for its classification.
    """
    base_root = _category_storage_root(validated.category)
    target_dir = (base_root / validated.category).resolve()
    if not _is_within_or_equal(target_dir, base_root):
        raise ValidationError("Invalid media storage directory.")
    target_dir.mkdir(parents=True, exist_ok=True)

    stored_name = f"{uuid.uuid4().hex}_{validated.normalized_stem}{validated.extension}"
    destination = (target_dir / stored_name).resolve()
    if not _is_within_or_equal(destination, target_dir):
        raise ValidationError("Resolved upload path escapes storage boundary.")
    for forbidden in _forbidden_app_roots():
        if _is_within_or_equal(destination, forbidden):
            raise ValidationError("Upload path cannot target application source or static directories.")

    fd, tmp_path = tempfile.mkstemp(prefix=".upload_", dir=str(target_dir))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(validated.content)
        try:
            if os.name != "nt":
                os.chmod(tmp_path, int(getattr(settings, "FILE_UPLOAD_PERMISSIONS", 0o640)))
        except OSError:
            pass
        os.replace(tmp_path, destination)
    except Exception:
        try:
            if os.path.exists(tmp_path):
                os.unlink(tmp_path)
        except OSError:
            pass
        raise

    logger.info(
        "Stored validated media upload",
        extra={
            "event": "media_upload_stored",
            "category": validated.category,
            "classification": validated.classification,
            "stored_filename": stored_name,
            "content_type": validated.content_type,
            "size": validated.size,
        },
    )

    return {
        "category": validated.category,
        "classification": validated.classification,
        "filename": stored_name,
        "content_type": validated.content_type,
        "size": validated.size,
    }


def build_protected_media_response(category: str, filename: str, *, inline: bool = False) -> FileResponse:
    """
    Safely opens and returns a stored media file with strict traversal checks,
    nosniff, sandbox CSP, and safe Content-Disposition headers.
    Must only be called AFTER server-side authorization succeeds.
    """
    if category not in MEDIA_CATEGORIES:
        raise Http404("Media category not found.")

    if (
        not isinstance(filename, str)
        or not _SAFE_STORED_FILENAME_RE.fullmatch(filename)
        or "/" in filename
        or "\\" in filename
        or ".." in filename
    ):
        raise Http404("Media file not found.")

    ext = Path(filename).suffix.lower()
    if ext not in MEDIA_CATEGORIES[category]["allowed_extensions"]:
        raise Http404("Media file not found.")

    base_root = _category_storage_root(category)
    target_dir = (base_root / category).resolve()
    file_path = (target_dir / filename).resolve()
    if not _is_within_or_equal(file_path, target_dir) or not file_path.is_file():
        raise Http404("Media file not found.")

    canonical_mime = CANONICAL_MIME_BY_EXT.get(ext, "application/octet-stream")
    allow_inline = inline and ext in {".png", ".jpg", ".jpeg", ".webp"}
    disposition = "inline" if allow_inline else "attachment"

    response = FileResponse(open(file_path, "rb"), content_type=canonical_mime)
    response["Content-Disposition"] = f'{disposition}; filename="{filename}"'
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    return response
