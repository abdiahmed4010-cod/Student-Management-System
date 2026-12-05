"""
Explicit-allowlist CORS middleware for AL-IMAAMA (Phase 2 / DEP-07).

Implemented using standard Django APIs only (no third-party dependency install required).
- Rejects wildcard '*' origins unconditionally.
- Never echoes arbitrary origins or grants credentials to untrusted origins.
- Handles CORS preflight OPTIONS requests and attaches Vary: Origin.
"""

from django.conf import settings
from django.http import HttpResponse


def _normalized_allowed_origins() -> set[str]:
    raw_origins = getattr(settings, "CORS_ALLOWED_ORIGINS", []) or []
    allowed: set[str] = set()
    for origin in raw_origins:
        if not isinstance(origin, str):
            continue
        cleaned = origin.strip().rstrip("/")
        if not cleaned or cleaned == "*" or "*" in cleaned:
            continue
        if cleaned.startswith("http://") or cleaned.startswith("https://"):
            allowed.add(cleaned)
    return allowed


class ExplicitCORSMiddleware:
    """Enforces an explicit Origin allowlist for cross-origin API requests."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        origin = request.headers.get("Origin", "").strip().rstrip("/")
        is_preflight = (
            request.method == "OPTIONS"
            and bool(origin)
            and bool(request.headers.get("Access-Control-Request-Method"))
        )

        allowed_origins = _normalized_allowed_origins()
        origin_allowed = bool(origin) and origin in allowed_origins

        if is_preflight:
            if not origin_allowed:
                response = HttpResponse(status=403)
                response["Vary"] = "Origin"
                return response

            response = HttpResponse(status=200)
            self._apply_cors_headers(response, origin, include_preflight=True)
            return response

        response = self.get_response(request)
        if origin_allowed:
            self._apply_cors_headers(response, origin, include_preflight=False)
        elif origin:
            existing_vary = response.get("Vary", "")
            if "Origin" not in existing_vary:
                response["Vary"] = f"{existing_vary}, Origin" if existing_vary else "Origin"
        return response

    @staticmethod
    def _apply_cors_headers(response, origin: str, *, include_preflight: bool):
        response["Access-Control-Allow-Origin"] = origin
        existing_vary = response.get("Vary", "")
        if "Origin" not in existing_vary:
            response["Vary"] = f"{existing_vary}, Origin" if existing_vary else "Origin"

        if getattr(settings, "CORS_ALLOW_CREDENTIALS", False):
            response["Access-Control-Allow-Credentials"] = "true"

        if include_preflight:
            methods = getattr(
                settings,
                "CORS_ALLOWED_METHODS",
                ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"),
            )
            headers = getattr(
                settings,
                "CORS_ALLOWED_HEADERS",
                ("Authorization", "Content-Type", "Accept", "Idempotency-Key", "X-CSRFToken"),
            )
            max_age = getattr(settings, "CORS_PREFLIGHT_MAX_AGE", 600)
            response["Access-Control-Allow-Methods"] = ", ".join(methods)
            response["Access-Control-Allow-Headers"] = ", ".join(headers)
            response["Access-Control-Max-Age"] = str(max_age)
