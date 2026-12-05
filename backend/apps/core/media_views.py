"""
Authorized Media Upload & Private Document Serving API Views (Phase 2 / DEP-11).

Enforces server-side RBAC before accepting uploads or serving private institutional files.
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import status
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsAuthenticatedActiveUser
from apps.accounts.rbac import check_permission
from config.media_security import (
    MEDIA_CATEGORIES,
    build_protected_media_response,
    safe_store_media_file,
    validate_uploaded_file,
)


def _can_upload_media(user, category: str = "private_documents") -> bool:
    if not user or getattr(user, "role", None) != "ADMIN":
        return False
    if category == "certificates":
        return check_permission(user, "certificates", "add")
    return check_permission(user, "settings", "add") or check_permission(user, "students", "add")


def _can_view_private_media(user, category: str = "private_documents") -> bool:
    if not user or getattr(user, "role", None) != "ADMIN":
        return False
    if category == "certificates":
        return check_permission(user, "certificates", "view")
    return check_permission(user, "settings", "view") or check_permission(user, "students", "view")


class ProtectedMediaUploadView(APIView):
    """
    POST /api/v1/media/documents/
    Accepts validated institutional media uploads into isolated public or private storage.
    Enforces category-specific RBAC (including strict `certificates` module checks).
    """

    permission_classes = [IsAuthenticatedActiveUser]
    parser_classes = [MultiPartParser]

    def post(self, request):
        category = (request.data.get("category") or "private_documents").strip()
        if category not in MEDIA_CATEGORIES:
            return Response(
                {"detail": "Unsupported media upload category."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not _can_upload_media(request.user, category):
            return Response(
                {"detail": "You do not have permission to upload institutional media."},
                status=status.HTTP_403_FORBIDDEN,
            )

        uploaded = request.FILES.get("file")
        try:
            validated = validate_uploaded_file(uploaded, category=category)
            stored = safe_store_media_file(validated)
        except DjangoValidationError as exc:
            msg = exc.messages[0] if getattr(exc, "messages", None) else str(exc)
            return Response({"detail": msg}, status=status.HTTP_400_BAD_REQUEST)

        return Response(stored, status=status.HTTP_201_CREATED)


class ProtectedMediaDownloadView(APIView):
    """
    GET /api/v1/media/documents/<category>/<filename>/
    Enforces server-side category-specific RBAC before streaming stored institutional documents.
    """

    permission_classes = [IsAuthenticatedActiveUser]

    def get(self, request, category: str, filename: str):
        if category not in MEDIA_CATEGORIES:
            return Response(
                {"detail": "Unsupported media document category."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not _can_view_private_media(request.user, category):
            return Response(
                {"detail": "You do not have permission to access private institutional documents."},
                status=status.HTTP_403_FORBIDDEN,
            )
        inline = request.query_params.get("inline", "").strip().lower() in {"1", "true"}
        return build_protected_media_response(category, filename, inline=inline)
