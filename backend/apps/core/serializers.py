"""
Serializers for SystemSetting singleton (Stage 3.8).
"""

import posixpath
from urllib.parse import unquote, urlparse

from rest_framework import serializers
from apps.core.models import SystemSetting
from config.media_security import DANGEROUS_EXTENSIONS

_ALLOWED_LOGO_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp")
_FORBIDDEN_ENCODED_SUBSTRINGS = ("%2e", "%2f", "%5c", "%00")


def _fully_unquote(value: str, max_rounds: int = 4) -> str:
    current = value
    for _ in range(max_rounds):
        decoded = unquote(current)
        if decoded == current:
            break
        current = decoded
    return current


def _validate_logo_filename(filename: str) -> None:
    if not filename or filename in {".", ".."} or filename.startswith(".") or filename.endswith("."):
        raise serializers.ValidationError("Invalid institution logo filename.")
    parts = filename.split(".")
    if len(parts) < 2:
        raise serializers.ValidationError("Institution logo must include a valid image extension.")
    ext_segments = [seg.lower() for seg in parts[1:]]
    for seg in ext_segments:
        if not seg or seg in DANGEROUS_EXTENSIONS:
            raise serializers.ValidationError(
                f"Disallowed or dangerous extension '.{seg}' is not permitted in institution_logo."
            )
    final_ext = f".{ext_segments[-1]}"
    if final_ext not in _ALLOWED_LOGO_EXTENSIONS:
        raise serializers.ValidationError(
            "Institution logo must end with a PNG, JPG, JPEG, or WEBP image extension."
        )


class SystemSettingSerializer(serializers.ModelSerializer):
    class Meta:
        model = SystemSetting
        fields = [
            "id",
            "institution_name",
            "institution_logo",
            "contact_phone",
            "contact_email",
            "address",
            "academic_year",
            "current_term",
            "class_fee_monthly",
            "school_fee_monthly",
            "currency_symbol",
            "result_calc_method",
            "weighted_midterm",
            "weighted_final",
            "updated_at",
        ]
        read_only_fields = ["id", "updated_at"]

    def validate_institution_logo(self, value):
        if not isinstance(value, str):
            raise serializers.ValidationError("Institution logo path must be a string.")
        raw = value.strip()
        if not raw:
            raise serializers.ValidationError("Institution logo path cannot be empty.")

        raw_lower = raw.lower()
        if any(token in raw_lower for token in _FORBIDDEN_ENCODED_SUBSTRINGS):
            raise serializers.ValidationError("Percent-encoded path manipulation is not permitted in institution_logo.")

        decoded = _fully_unquote(raw)
        for candidate in (raw, decoded):
            if "\x00" in candidate or any(ord(ch) < 32 for ch in candidate):
                raise serializers.ValidationError("Institution logo contains invalid control characters.")
            if "\\" in candidate or ".." in candidate:
                raise serializers.ValidationError("Path traversal characters are not permitted in institution_logo.")

        decoded_lower = decoded.lower()
        if raw_lower.startswith(("javascript:", "vbscript:", "data:", "file:")) or decoded_lower.startswith(
            ("javascript:", "vbscript:", "data:", "file:")
        ):
            raise serializers.ValidationError("Unsafe URL scheme is not permitted for institution_logo.")

        if raw_lower.startswith("https://"):
            parsed = urlparse(raw)
            if not parsed.netloc or parsed.username or parsed.password or "@" in parsed.netloc:
                raise serializers.ValidationError("External institution_logo URL must be a valid HTTPS host.")
            decoded_path = _fully_unquote(parsed.path or "")
            if "\\" in decoded_path or ".." in decoded_path or "\x00" in decoded_path:
                raise serializers.ValidationError("Path traversal is not permitted in institution_logo URL.")
            segments = [seg for seg in decoded_path.split("/") if seg]
            if not segments or any(seg in {".", ".."} for seg in segments):
                raise serializers.ValidationError("External institution_logo URL has an invalid path.")
            _validate_logo_filename(segments[-1])
            return raw

        if raw.startswith(("/assets/", "/media/")):
            if "?" in raw or "#" in raw or ";" in raw:
                raise serializers.ValidationError("Query strings or fragments are not permitted in local institution_logo paths.")
            segments = [seg for seg in decoded.split("/") if seg]
            if len(segments) < 2 or any(seg in {".", ".."} for seg in segments):
                raise serializers.ValidationError("Invalid local institution_logo path.")
            normalized = posixpath.normpath(decoded)
            if not normalized.startswith(("/assets/", "/media/")):
                raise serializers.ValidationError("Normalized institution_logo path escapes allowed directories.")
            _validate_logo_filename(normalized.rsplit("/", 1)[-1])
            return normalized

        raise serializers.ValidationError(
            "institution_logo must be a safe /assets/ or /media/ image path (PNG, JPG, JPEG, or WEBP)."
        )

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        # Compatibility aliases for frontend
        ret["institutionName"] = ret.get("institution_name")
        ret["contactPhone"] = ret.get("contact_phone")
        ret["contactEmail"] = ret.get("contact_email")
        ret["currencySymbol"] = ret.get("currency_symbol")
        ret["classFeeMonthly"] = float(ret.get("class_fee_monthly") or 0)
        ret["schoolFeeMonthly"] = float(ret.get("school_fee_monthly") or 0)
        ret["academicYear"] = ret.get("academic_year")
        ret["currentTerm"] = ret.get("current_term")
        ret["weightedMidterm"] = float(ret.get("weighted_midterm") or 40)
        ret["weightedFinal"] = float(ret.get("weighted_final") or 60)
        return ret
