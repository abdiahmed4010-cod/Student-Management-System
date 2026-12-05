"""
Authentication, User Management and RBAC API Views for STUDENTLY (Stages 3.3 & 3.6).

Endpoints:
- POST /api/v1/auth/token/
- POST /api/v1/auth/token/refresh/
- POST /api/v1/auth/token/verify/
- GET, POST /api/v1/users/
- GET, PATCH, DELETE /api/v1/users/{id}/
- GET /api/v1/users/me/
- POST /api/v1/users/{id}/reset-password/
- GET, PUT, PATCH /api/v1/users/{id}/permissions/
- POST /api/v1/users/{id}/apply-profile/
"""

import hashlib
import logging
from urllib.parse import urlencode, urlsplit

from django.conf import settings
from django.contrib.auth.tokens import default_token_generator
from django.core.mail import EmailMultiAlternatives
from django.db import transaction
from django.template.loader import render_to_string
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode
from rest_framework import exceptions, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle, SimpleRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import InvalidToken, TokenError
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import (
    TokenObtainPairView,
    TokenRefreshView,
    TokenVerifyView,
)

from apps.accounts.models import PasswordResetOutbox, User
from apps.accounts.password_reset_outbox import (
    enqueue_password_reset_email,
    is_password_reset_delivery_ready,
    send_password_reset_email_for_user,
)
from apps.accounts.permissions import CanManageUsers, IsAuthenticatedActiveUser
from apps.accounts.rbac import (
    bulk_set_user_permissions,
    get_user_effective_permissions,
    provision_user_permissions,
)
from apps.accounts.serializers import (
    ChangePasswordSerializer,
    PasswordResetConfirmSerializer,
    PasswordResetRequestSerializer,
    PasswordResetSerializer,
    PermissionsUpdateSerializer,
    StudentlyTokenObtainPairSerializer,
    StudentlyTokenRefreshSerializer,
    UserCreateSerializer,
    UserSerializer,
    UserUpdateSerializer,
    is_user_eligible_for_password_reset,
)

logger = logging.getLogger("studently.security")


def _get_refresh_cookie_settings():
    lifetime = settings.SIMPLE_JWT.get("REFRESH_TOKEN_LIFETIME")
    max_age = int(lifetime.total_seconds()) if lifetime else 7 * 24 * 60 * 60
    return {
        "key": getattr(settings, "JWT_REFRESH_COOKIE_NAME", "alimaama_refresh_token"),
        "path": getattr(settings, "JWT_REFRESH_COOKIE_PATH", "/api/v1/auth/"),
        "httponly": getattr(settings, "JWT_REFRESH_COOKIE_HTTPONLY", True),
        "secure": getattr(settings, "JWT_REFRESH_COOKIE_SECURE", not settings.DEBUG),
        "samesite": getattr(settings, "JWT_REFRESH_COOKIE_SAMESITE", "Lax"),
        "max_age": max_age,
    }


def _set_refresh_cookie(response: Response, refresh_token: str) -> None:
    cfg = _get_refresh_cookie_settings()
    response.set_cookie(
        key=cfg["key"],
        value=refresh_token,
        max_age=cfg["max_age"],
        path=cfg["path"],
        secure=cfg["secure"],
        httponly=cfg["httponly"],
        samesite=cfg["samesite"],
    )


def _clear_refresh_cookie(response: Response) -> None:
    cfg = _get_refresh_cookie_settings()
    response.delete_cookie(
        key=cfg["key"],
        path=cfg["path"],
        samesite=cfg["samesite"],
    )


def _apply_no_store_headers(response: Response) -> Response:
    response["Cache-Control"] = "no-store"
    response["Pragma"] = "no-cache"
    return response


def _wants_cookie_only_transport(request) -> bool:
    return request.headers.get("X-Auth-Transport", "").strip().lower() == "cookie"


def _extract_origin(url: str) -> str:
    if not url:
        return ""
    parsed = urlsplit(url.strip())
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    return ""


def _enforce_cookie_csrf_protection(request) -> None:
    """
    CSRF defense-in-depth for HttpOnly cookie-authenticated refresh and logout requests.
    Requires:
    1. Explicit non-simple custom header `X-Requested-With: XMLHttpRequest`.
    2. Trusted Origin/Referer matching same-origin, CSRF_TRUSTED_ORIGINS, or CORS_ALLOWED_ORIGINS.
    3. Rejection of untrusted cross-site Fetch metadata (`Sec-Fetch-Site: cross-site`).
    """
    requested_with = request.headers.get("X-Requested-With", "").strip()
    if requested_with != "XMLHttpRequest":
        raise exceptions.PermissionDenied(
            "CSRF protection: Missing or invalid X-Requested-With header for cookie authentication."
        )

    scheme = "https" if request.is_secure() else "http"
    host = request.get_host()
    same_origin = f"{scheme}://{host}".rstrip("/")
    trusted = {same_origin}
    for origin in getattr(settings, "CSRF_TRUSTED_ORIGINS", []) or []:
        cleaned = str(origin).strip().rstrip("/")
        if cleaned and "*" not in cleaned:
            trusted.add(cleaned)
    for origin in getattr(settings, "CORS_ALLOWED_ORIGINS", []) or []:
        cleaned = str(origin).strip().rstrip("/")
        if cleaned and "*" not in cleaned:
            trusted.add(cleaned)

    origin = request.headers.get("Origin", "").strip().rstrip("/")
    if origin and origin not in trusted:
        raise exceptions.PermissionDenied("CSRF protection: Untrusted request Origin.")

    if not origin:
        referer = request.headers.get("Referer", "").strip()
        if referer:
            ref_origin = _extract_origin(referer)
            if not ref_origin or ref_origin not in trusted:
                raise exceptions.PermissionDenied("CSRF protection: Untrusted request Referer.")

    sec_fetch_site = request.headers.get("Sec-Fetch-Site", "").strip().lower()
    if sec_fetch_site == "cross-site":
        if not (
            origin
            and origin in (getattr(settings, "CORS_ALLOWED_ORIGINS", []) or [])
            and getattr(settings, "CORS_ALLOW_CREDENTIALS", False)
        ):
            raise exceptions.PermissionDenied("CSRF protection: Cross-site cookie request rejected.")


class StudentlyTokenObtainPairView(TokenObtainPairView):
    """
    Public authentication endpoint issuing JWT credentials (throttled).
    Always sets the refresh token in a hardened HttpOnly cookie.
    When browser clients send `X-Auth-Transport: cookie`, the refresh token is
    withheld from the JSON response body so JavaScript never has access to it.
    """

    permission_classes = [permissions.AllowAny]
    serializer_class = StudentlyTokenObtainPairSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_token"

    def post(self, request, *args, **kwargs):
        response = super().post(request, *args, **kwargs)
        if response.status_code == status.HTTP_200_OK and isinstance(response.data, dict):
            refresh_token = response.data.get("refresh")
            if refresh_token:
                _set_refresh_cookie(response, refresh_token)
                if _wants_cookie_only_transport(request):
                    response.data.pop("refresh", None)
        return _apply_no_store_headers(response)


class StudentlyTokenRefreshView(TokenRefreshView):
    """
    Public token-refresh endpoint exchanging a valid refresh token (throttled).
    Supports HttpOnly cookie transport (with CSRF/Origin enforcement) as well as
    explicit JSON refresh payloads for non-browser API clients.
    Rotates and blacklists prior refresh tokens and updates the HttpOnly cookie.
    """

    permission_classes = [permissions.AllowAny]
    serializer_class = StudentlyTokenRefreshSerializer
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_token_refresh"

    def post(self, request, *args, **kwargs):
        cookie_name = _get_refresh_cookie_settings()["key"]
        body_refresh = request.data.get("refresh") if hasattr(request, "data") and isinstance(request.data, dict) else None
        cookie_refresh = request.COOKIES.get(cookie_name)
        using_cookie = not body_refresh and bool(cookie_refresh)

        if using_cookie:
            _enforce_cookie_csrf_protection(request)
            serializer_input = {"refresh": cookie_refresh}
        else:
            serializer_input = request.data

        serializer = self.get_serializer(data=serializer_input)
        try:
            serializer.is_valid(raise_exception=True)
        except (TokenError, InvalidToken) as exc:
            detail = getattr(exc, "detail", None)
            if isinstance(detail, dict) and "detail" in detail:
                payload = {"detail": str(detail["detail"])}
            elif detail:
                payload = {"detail": str(detail)}
            else:
                payload = {"detail": str(exc.args[0]) if exc.args else "Token is invalid or expired."}
            error_resp = Response(payload, status=status.HTTP_401_UNAUTHORIZED)
            if using_cookie:
                _clear_refresh_cookie(error_resp)
            return _apply_no_store_headers(error_resp)
        except exceptions.ValidationError as exc:
            error_resp = Response(exc.detail, status=status.HTTP_400_BAD_REQUEST)
            if using_cookie:
                _clear_refresh_cookie(error_resp)
            return _apply_no_store_headers(error_resp)

        data = dict(serializer.validated_data)
        new_refresh = data.get("refresh")
        if using_cookie or _wants_cookie_only_transport(request):
            data.pop("refresh", None)

        response = Response(data, status=status.HTTP_200_OK)
        if new_refresh:
            _set_refresh_cookie(response, new_refresh)
        return _apply_no_store_headers(response)


class StudentlyTokenVerifyView(TokenVerifyView):
    """Public token-verification endpoint validating token signature/expiry (throttled)."""
    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_token_verify"


class CurrentUserView(APIView):
    """Returns profile and effective permissions for the currently authenticated active user."""
    permission_classes = [IsAuthenticatedActiveUser]

    def get(self, request):
        serializer = UserSerializer(request.user)
        return _apply_no_store_headers(Response(serializer.data))


class LogoutView(APIView):
    """
    Blacklists the active user's refresh token (from HttpOnly cookie or JSON body)
    and clears the HttpOnly refresh cookie.
    - Rejects unauthenticated/inactive users (IsAuthenticatedActiveUser).
    - Enforces CSRF Origin & X-Requested-With checks when using cookie transport.
    - Verifies the refresh token belongs to `request.user` before revoking.
    - Never silently reports revocation success on malformed or foreign tokens.
    """

    permission_classes = [IsAuthenticatedActiveUser]

    def post(self, request):
        cookie_name = _get_refresh_cookie_settings()["key"]
        body_refresh = request.data.get("refresh") if hasattr(request, "data") and isinstance(request.data, dict) else None
        cookie_refresh = request.COOKIES.get(cookie_name)
        using_cookie = not body_refresh and bool(cookie_refresh)

        if using_cookie:
            _enforce_cookie_csrf_protection(request)

        refresh_token = body_refresh or cookie_refresh
        if not refresh_token:
            resp = Response(
                {"success": True, "revoked": False, "detail": "No refresh token was provided to revoke."},
                status=status.HTTP_200_OK,
            )
            _clear_refresh_cookie(resp)
            return _apply_no_store_headers(resp)

        try:
            token = RefreshToken(refresh_token)
            token_user_id = str(token.get("user_id") or "")
            if token_user_id and token_user_id != str(request.user.id):
                resp = Response(
                    {"success": False, "revoked": False, "detail": "Refresh token does not belong to the authenticated user."},
                    status=status.HTTP_403_FORBIDDEN,
                )
                return _apply_no_store_headers(resp)
            token.blacklist()
        except (TokenError, InvalidToken) as exc:
            # Already-blacklisted token is idempotently revoked; malformed tokens fail cleanly.
            err_msg = str(exc).lower()
            if "blacklisted" in err_msg:
                resp = Response({"success": True, "revoked": True}, status=status.HTTP_200_OK)
                _clear_refresh_cookie(resp)
                return _apply_no_store_headers(resp)
            resp = Response(
                {"success": False, "revoked": False, "detail": "Invalid refresh token."},
                status=status.HTTP_400_BAD_REQUEST,
            )
            _clear_refresh_cookie(resp)
            return _apply_no_store_headers(resp)

        resp = Response({"success": True, "revoked": True}, status=status.HTTP_200_OK)
        _clear_refresh_cookie(resp)
        return _apply_no_store_headers(resp)


def _revoke_user_refresh_tokens(user):
    """Blacklist all outstanding SimpleJWT refresh tokens belonging to `user`."""
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


class ChangePasswordView(APIView):
    """Authenticated self-service password change endpoint verifying current password via Django."""
    permission_classes = [IsAuthenticatedActiveUser]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_change_password"

    def post(self, request):
        user = request.user
        if not user.is_active or getattr(user, "status", "Active") != "Active":
            return Response(
                {"detail": "Inactive accounts cannot change passwords."},
                status=status.HTTP_403_FORBIDDEN,
            )

        serializer = ChangePasswordSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            user.set_password(serializer.validated_data["resolved_password"])
            user.save(update_fields=["password"])
            _revoke_user_refresh_tokens(user)

        resp = Response(
            {"success": True, "detail": "Password updated successfully."},
            status=status.HTTP_200_OK,
        )
        _clear_refresh_cookie(resp)
        return _apply_no_store_headers(resp)


class PasswordResetEmailThrottle(SimpleRateThrottle):
    """
    Rate-limits repeated password reset requests targeting the same normalized email
    regardless of client IP. Runs before any database lookup so throttling never
    discloses account existence.
    """

    scope = "auth_password_reset_email"

    def get_cache_key(self, request, view):
        raw_email = None
        if hasattr(request, "data") and isinstance(request.data, dict):
            raw_email = request.data.get("email")
        if not isinstance(raw_email, str) or not raw_email.strip():
            return None
        normalized = raw_email.strip().lower()
        ident = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
        return self.cache_format % {"scope": self.scope, "ident": ident}


class PasswordResetRequestView(APIView):
    """
    Unauthenticated self-service password reset request endpoint (IP + per-email throttled).
    Always returns an identical generic HTTP 200 response for known, unknown, inactive,
    and ineligible accounts. Uses a database-backed outbox by default so SMTP network I/O
    is decoupled from the HTTP response (eliminating SMTP latency timing side-channels).
    """

    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle, PasswordResetEmailThrottle]
    throttle_scope = "auth_password_reset"

    GENERIC_DETAIL = (
        "If an eligible account exists for this email, password reset instructions will be sent."
    )

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        email = serializer.validated_data["email"]

        user = User.objects.select_related("teacher").filter(email__iexact=email).first()
        if is_user_eligible_for_password_reset(user):
            ready, reason = is_password_reset_delivery_ready()
            if not ready:
                logger.error("Password reset email aborted: %s", reason)
            elif getattr(settings, "PASSWORD_RESET_USE_OUTBOX", True):
                try:
                    enqueue_password_reset_email(user)
                except Exception as exc:
                    logger.error(
                        "Password reset outbox enqueue failed for user_id=%s (%s)",
                        user.id,
                        type(exc).__name__,
                    )
            else:
                try:
                    send_password_reset_email_for_user(user)
                except Exception as exc:
                    # Log only safe diagnostic metadata — never tokens, URLs, or SMTP secrets.
                    logger.error(
                        "Password reset email delivery failed for user_id=%s (%s)",
                        user.id,
                        type(exc).__name__,
                    )

        return _apply_no_store_headers(
            Response(
                {"success": True, "detail": self.GENERIC_DETAIL},
                status=status.HTTP_200_OK,
            )
        )


class PasswordResetConfirmView(APIView):
    """
    Unauthenticated self-service password reset confirmation endpoint (throttled).
    Validates uid, single-use time-limited token, active account eligibility, and Django
    password validators; atomically locks ONLY the target User row, updates the password,
    revokes all outstanding JWT refresh tokens, expires any pending outbox entries for
    the user, and clears the HttpOnly refresh cookie.
    """

    permission_classes = [permissions.AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "auth_password_reset_confirm"

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        target_user = serializer.validated_data["user"]
        raw_token = serializer.validated_data["token"]
        new_password = serializer.validated_data["resolved_password"]

        with transaction.atomic():
            # Lock ONLY the target User row (avoiding LEFT OUTER JOIN lock on studently_teachers).
            # When teacher_id is set, is_user_eligible_for_password_reset fetches Teacher via a
            # separate non-locking SELECT.
            locked_user = (
                User.objects.select_for_update()
                .filter(pk=target_user.pk)
                .first()
            )
            if not is_user_eligible_for_password_reset(locked_user) or not default_token_generator.check_token(
                locked_user, raw_token
            ):
                return _apply_no_store_headers(
                    Response(
                        {"detail": PasswordResetConfirmSerializer.INVALID_LINK_MSG},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                )

            locked_user.set_password(new_password)
            locked_user.save(update_fields=["password"])
            _revoke_user_refresh_tokens(locked_user)
            PasswordResetOutbox.objects.filter(
                user=locked_user,
                status=PasswordResetOutbox.STATUS_PENDING,
            ).update(status=PasswordResetOutbox.STATUS_EXPIRED)

        resp = Response(
            {
                "success": True,
                "detail": "Your password has been reset successfully. You can now sign in with your new password.",
            },
            status=status.HTTP_200_OK,
        )
        _clear_refresh_cookie(resp)
        return _apply_no_store_headers(resp)


class UserViewSet(viewsets.ModelViewSet):
    """
    CRUD and RBAC permission management ViewSet for STUDENTLY user accounts.
    Protected by fail-closed CanManageUsers permission class.
    """

    queryset = User.objects.all().select_related("teacher").order_by("email")
    permission_classes = [IsAuthenticated, CanManageUsers]
    module_name = "users"

    def get_permissions(self):
        if self.action == "me":
            return [IsAuthenticatedActiveUser()]
        return super().get_permissions()

    def get_serializer_class(self):
        if self.action == "create":
            return UserCreateSerializer
        elif self.action in ["update", "partial_update"]:
            return UserUpdateSerializer
        elif self.action == "reset_password":
            return PasswordResetSerializer
        elif self.action == "permissions" and self.request.method in ["PUT", "PATCH"]:
            return PermissionsUpdateSerializer
        return UserSerializer

    @action(detail=False, methods=["get"], url_path="me")
    def me(self, request):
        """Returns currently authenticated user profile and effective permissions."""
        serializer = UserSerializer(request.user, context={"request": request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    def destroy(self, request, *args, **kwargs):
        """Deletes or deactivates a user account with anti-escalation safeguards."""
        target_user = self.get_object()

        # Prevent self-deletion
        if target_user.id == request.user.id:
            return Response(
                {"detail": "Users cannot delete their own account."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Prevent non-superusers from deleting superusers
        if target_user.is_superuser and not request.user.is_superuser:
            raise exceptions.PermissionDenied("Non-superusers cannot delete superuser accounts.")

        target_user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=["post"], url_path="reset-password")
    def reset_password(self, request, pk=None):
        """Resets a user's password with password validation and anti-escalation."""
        target_user = self.get_object()

        # Anti-privilege escalation: cannot reset superuser password unless superuser
        if target_user.is_superuser and not request.user.is_superuser:
            raise exceptions.PermissionDenied("Non-superusers cannot reset superuser passwords.")

        serializer = PasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        with transaction.atomic():
            target_user.set_password(serializer.validated_data["resolved_password"])
            target_user.save(update_fields=["password"])
            _revoke_user_refresh_tokens(target_user)

        return Response(
            {"success": True, "detail": "Password reset successfully."},
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["get", "put", "patch"], url_path="permissions")
    def permissions(self, request, pk=None):
        """Retrieves or updates granular per-module permissions for a user."""
        target_user = self.get_object()

        if request.method in ["GET", "HEAD", "OPTIONS"]:
            return Response(
                {
                    "userId": str(target_user.id),
                    "email": target_user.email,
                    "role": target_user.role,
                    "permissions": get_user_effective_permissions(target_user),
                },
                status=status.HTTP_200_OK,
            )

        # PUT or PATCH
        serializer = PermissionsUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        perms_data = serializer.validated_data["permissions"]
        try:
            bulk_set_user_permissions(
                target_user=target_user,
                permissions_dict=perms_data,
                requesting_user=request.user,
            )
        except Exception as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "success": True,
                "userId": str(target_user.id),
                "permissions": get_user_effective_permissions(target_user),
            },
            status=status.HTTP_200_OK,
        )

    @action(detail=True, methods=["post"], url_path="apply-profile")
    def apply_profile(self, request, pk=None):
        """Applies a standard RBAC provisioning profile to the target user."""
        target_user = self.get_object()
        profile_name = request.data.get("profile")
        if not profile_name:
            return Response(
                {"detail": "Field 'profile' is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # Anti-escalation: non-superusers cannot provision full_admin or modify superuser
        if target_user.is_superuser and not request.user.is_superuser:
            raise exceptions.PermissionDenied("Non-superusers cannot modify superusers.")

        if profile_name == "full_admin" and not request.user.is_superuser:
            raise exceptions.PermissionDenied("Only superusers can provision full_admin profile.")

        try:
            provision_user_permissions(target_user, profile_name)
        except Exception as exc:
            return Response(
                {"detail": str(exc)},
                status=status.HTTP_400_BAD_REQUEST,
            )

        return Response(
            {
                "success": True,
                "profile": profile_name,
                "permissions": get_user_effective_permissions(target_user),
            },
            status=status.HTTP_200_OK,
        )
