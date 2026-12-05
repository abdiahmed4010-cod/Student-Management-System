"""
DRF Permission Classes for STUDENTLY RBAC (Stage 3.6).

Authoritative Specification:
- documentation/phase-2/DJANGO_MODEL_SPECIFICATIONS.md (Section 2.1.1 Subsection 3)
"""

from rest_framework import permissions
from apps.accounts.models import VALID_ROLES
from apps.accounts.rbac import normalize_action, check_object_boundary


def is_active_valid_user(user) -> bool:
    """
    Fail-closed active-user and role-integrity check shared across all DRF permissions.
    Ensures missing or invalid roles and inconsistent superuser flags never gain access.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False
    if not getattr(user, "is_active", False):
        return False
    if getattr(user, "status", None) != "Active":
        return False
    role = getattr(user, "role", None)
    if role not in VALID_ROLES:
        return False
    if getattr(user, "is_superuser", False) and role != "ADMIN":
        return False
    return True


class IsAuthenticatedActiveUser(permissions.BasePermission):
    """
    Default DRF permission requiring an authenticated user whose account is active
    (both `is_active=True` and institutional `status == 'Active'`) and has a valid role.
    Returns 401 when unauthenticated (via JWTAuthentication) and 403 when inactive or invalid.
    """

    def has_permission(self, request, view):
        return is_active_valid_user(getattr(request, "user", None))


class HasModulePermission(permissions.BasePermission):
    """
    DRF permission class evaluating User.has_perm() at the view action or HTTP method level.
    Evaluates:
    - User authentication and active status.
    - View's declared module_name (or basename).
    - Maps view.action or request.method to standard action flags (can_view, can_add, etc.).
    - Superusers receive unrestricted access.
    - Teachers and Admins evaluate against fail-closed RBAC records.
    """

    module_name = None

    ACTION_MAP = {
        "list": "can_view",
        "retrieve": "can_view",
        "create": "can_add",
        "update": "can_edit",
        "partial_update": "can_edit",
        "destroy": "can_delete",
        "export": "can_export",
        "print": "can_print",
        "import_data": "can_import",
    }

    METHOD_MAP = {
        "GET": "can_view",
        "OPTIONS": "can_view",
        "HEAD": "can_view",
        "POST": "can_add",
        "PUT": "can_edit",
        "PATCH": "can_edit",
        "DELETE": "can_delete",
    }

    def get_module_name(self, view):
        return getattr(view, "module_name", None) or getattr(view, "basename", None) or self.module_name

    def has_permission(self, request, view):
        if not is_active_valid_user(getattr(request, "user", None)):
            return False

        if request.user.role == "ADMIN" and request.user.is_superuser:
            return True

        module = self.get_module_name(view)
        if not module:
            return False

        # Resolve action
        action_name = getattr(view, "action", None)
        action_flag = self.ACTION_MAP.get(action_name)
        if not action_flag:
            action_flag = self.METHOD_MAP.get(request.method, "can_view")

        perm_string = f"{module}.{action_flag}"
        return request.user.has_perm(perm_string)

    def has_object_permission(self, request, view, obj):
        if not is_active_valid_user(getattr(request, "user", None)):
            return False

        if request.user.role == "ADMIN" and request.user.is_superuser:
            return True

        # Admins evaluate module permissions
        if request.user.role == "ADMIN":
            return True

        # Teachers must satisfy object-level allocation boundaries
        if request.user.role == "TEACHER":
            module = self.get_module_name(view)
            action_name = getattr(view, "action", None)
            action_flag = self.ACTION_MAP.get(action_name) or self.METHOD_MAP.get(request.method, "can_view")
            return check_object_boundary(request.user, module, action_flag, obj)

        return False


class IsAssignedTeacherOrAdmin(permissions.BasePermission):
    """
    Object-level permission ensuring teachers only access resources in their assigned classrooms
    or subjects, while ADMINs and superusers hold broad access.
    """

    def has_permission(self, request, view):
        return is_active_valid_user(getattr(request, "user", None))

    def has_object_permission(self, request, view, obj):
        if not is_active_valid_user(getattr(request, "user", None)):
            return False

        if request.user.role == "ADMIN":
            return True

        if request.user.role == "TEACHER":
            module = getattr(view, "module_name", None) or getattr(view, "basename", "")
            action = getattr(view, "action", None) or request.method
            return check_object_boundary(request.user, module, action, obj)

        return False


class IsSuperUser(permissions.BasePermission):
    """Allows access only to active ADMIN accounts with is_superuser=True."""

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        return bool(
            is_active_valid_user(user)
            and user.role == "ADMIN"
            and user.is_superuser
        )


class IsAdminRole(permissions.BasePermission):
    """Allows access to active ADMIN accounts."""

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        return bool(is_active_valid_user(user) and user.role == "ADMIN")


class CanManageUsers(permissions.BasePermission):
    """Permission class for user account administration (/api/v1/users/)."""

    def has_permission(self, request, view):
        if not is_active_valid_user(getattr(request, "user", None)):
            return False

        if request.user.role == "ADMIN" and request.user.is_superuser:
            return True

        if request.user.role != "ADMIN":
            return False

        action_name = getattr(view, "action", None)
        if action_name in ["list", "retrieve"]:
            return request.user.has_perm("users.can_view")
        elif action_name == "create":
            return request.user.has_perm("users.can_add")
        elif action_name in ["update", "partial_update", "reset_password", "apply_profile"]:
            return request.user.has_perm("users.can_edit")
        elif action_name == "destroy":
            return request.user.has_perm("users.can_delete")
        elif action_name == "permissions":
            if request.method in ["GET", "HEAD", "OPTIONS"]:
                return request.user.has_perm("users.can_view")
            return request.user.has_perm("users.can_edit")

        # Fail closed for any unrecognized or unmapped action
        return False


def _is_truthy_flag(value) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in {"true", "1", "yes", "on"}
    return False


class CanManageAcademicYears(permissions.BasePermission):
    """
    Fail-closed granular RBAC permission class for /api/v1/academic-years/.

    Uses existing RBAC modules (`settings` for institutional calendar lifecycle
    management and `classes` for academic read-only access):
    - Read actions (`list`, `retrieve`, `current`, SAFE_METHODS only):
      - Active ADMIN: `settings.can_view` or `classes.can_view` (or superuser).
      - Active TEACHER: `classes.can_view` only (read-only).
    - Create (`create`):
      - Active ADMIN with `settings.can_add` (and `settings.can_edit` if
        requesting `is_current=True` on create).
    - Edit / Set Current / Close (`update`, `partial_update`, `set_current`, `close`):
      - Active ADMIN with `settings.can_edit`.
    - Delete (`destroy`):
      - Active ADMIN with `settings.can_delete`.
    - Any unknown/unmapped action or non-active/unauthenticated user: denied.
    """

    def has_permission(self, request, view):
        user = getattr(request, "user", None)
        if not is_active_valid_user(user):
            return False

        if user.role == "ADMIN" and user.is_superuser:
            return True

        action_name = getattr(view, "action", None)

        if action_name in {"list", "retrieve", "current"}:
            if request.method not in permissions.SAFE_METHODS:
                return False
            if user.role == "ADMIN":
                return user.has_perm("settings.can_view") or user.has_perm("classes.can_view")
            if user.role == "TEACHER":
                return user.has_perm("classes.can_view")
            return False

        # All mutating actions strictly require active ADMIN role
        if user.role != "ADMIN":
            return False

        if action_name == "create":
            if not user.has_perm("settings.can_add"):
                return False
            raw_is_current = None
            if hasattr(request, "data") and isinstance(request.data, dict):
                raw_is_current = request.data.get("is_current", request.data.get("isCurrent"))
            if raw_is_current is not None and _is_truthy_flag(raw_is_current):
                return user.has_perm("settings.can_edit")
            return True

        if action_name in {"update", "partial_update", "set_current", "close"}:
            return user.has_perm("settings.can_edit")

        if action_name == "destroy":
            return user.has_perm("settings.can_delete")

        # Fail closed for any unrecognized or unmapped action
        return False
