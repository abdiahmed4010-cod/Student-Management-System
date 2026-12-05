"""
Django Admin Access Control, RBAC Integration & Token Protection (Phase 2 / DEP-11).

Enforces:
- Only active, valid ADMIN accounts with explicit `is_staff=True` may access Django Admin.
- TEACHER accounts (even if `is_staff=True`) and non-staff ADMIN accounts are denied.
- Every registered ModelAdmin enforces authoritative STUDENTLY module RBAC (`check_permission`).
- Global `delete_selected` bulk action is disabled to prevent bypassing model immutability/lifecycle rules.
- Unused `auth.Group` is unregistered.
- SimpleJWT `OutstandingToken` and `BlacklistedToken` are replaced with superuser-only read-only
  views that exclude raw JWT `token` strings from Django Admin.
"""

from django.contrib import admin
from django.contrib.auth.models import Group

from apps.accounts.permissions import is_active_valid_user
from apps.accounts.rbac import check_permission


def is_active_admin_staff(user) -> bool:
    """
    Fail-closed gate for Django Admin entry.
    Requires authenticated, active, valid ADMIN role + explicit `is_staff=True`.
    TEACHER accounts and non-staff ADMIN accounts are unconditionally denied.
    """
    if not is_active_valid_user(user):
        return False
    if getattr(user, "role", None) != "ADMIN":
        return False
    return bool(getattr(user, "is_staff", False))


class RBACModelAdminMixin:
    """
    ModelAdmin mixin bridging Django Admin permission hooks to STUDENTLY's
    authoritative fail-closed RBAC engine without loosening User.has_perm().
    """

    rbac_module: str = ""
    extra_view_modules: tuple[str, ...] = ()
    read_only_admin: bool = False
    allow_delete: bool = True
    superuser_only: bool = False

    def _has_staff_access(self, request) -> bool:
        user = getattr(request, "user", None)
        if not is_active_admin_staff(user):
            return False
        if self.superuser_only:
            return bool(getattr(user, "is_superuser", False))
        return True

    def _check_rbac(self, request, action: str) -> bool:
        if not self._has_staff_access(request):
            return False
        user = request.user
        if user.is_superuser and user.role == "ADMIN":
            return True
        if not self.rbac_module:
            return False
        if check_permission(user, self.rbac_module, action):
            return True
        if action == "view":
            return any(check_permission(user, mod, "view") for mod in self.extra_view_modules)
        return False

    def has_module_permission(self, request):
        if not self._has_staff_access(request):
            return False
        if request.user.is_superuser and request.user.role == "ADMIN":
            return True
        return any(self._check_rbac(request, act) for act in ("view", "add", "edit", "delete"))

    def has_view_permission(self, request, obj=None):
        return self._check_rbac(request, "view")

    def has_add_permission(self, request):
        if self.read_only_admin:
            return False
        return self._check_rbac(request, "add")

    def has_change_permission(self, request, obj=None):
        if self.read_only_admin:
            return False
        return self._check_rbac(request, "edit")

    def has_delete_permission(self, request, obj=None):
        if self.read_only_admin or not self.allow_delete:
            return False
        return self._check_rbac(request, "delete")

    def get_actions(self, request):
        actions = super().get_actions(request)
        if self.read_only_admin or not self.allow_delete or not self.has_delete_permission(request):
            actions.pop("delete_selected", None)
        return actions


class RBACInlineMixin:
    """
    Reusable InlineModelAdmin mixin enforcing the exact same authoritative
    is_active_admin_staff + STUDENTLY RBAC module checks as RBACModelAdminMixin
    without loosening User.has_perm().
    """

    rbac_module: str = ""
    extra_view_modules: tuple[str, ...] = ()
    read_only_inline: bool = False
    allow_delete: bool = False
    superuser_only: bool = False

    def _has_staff_access(self, request) -> bool:
        user = getattr(request, "user", None)
        if not is_active_admin_staff(user):
            return False
        if self.superuser_only:
            return bool(getattr(user, "is_superuser", False))
        return True

    def _check_rbac(self, request, action: str) -> bool:
        if not self._has_staff_access(request):
            return False
        user = request.user
        if user.is_superuser and user.role == "ADMIN":
            return True
        if not self.rbac_module:
            return False
        if check_permission(user, self.rbac_module, action):
            return True
        if action == "view":
            return any(check_permission(user, mod, "view") for mod in self.extra_view_modules)
        return False

    def has_view_permission(self, request, obj=None):
        return self._check_rbac(request, "view")

    def has_add_permission(self, request, obj=None):
        if self.read_only_inline:
            return False
        return self._check_rbac(request, "add")

    def has_change_permission(self, request, obj=None):
        if self.read_only_inline:
            return False
        return self._check_rbac(request, "edit")

    def has_delete_permission(self, request, obj=None):
        if self.read_only_inline or not self.allow_delete:
            return False
        return self._check_rbac(request, "delete")


class HardenedOutstandingTokenAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    """Superuser-only read-only audit view for JWT tokens; raw `token` string is never exposed."""

    superuser_only = True
    read_only_admin = True
    allow_delete = False
    list_display = ("id", "jti", "user", "created_at", "expires_at")
    search_fields = ("jti", "user__email")
    ordering = ("-created_at",)
    exclude = ("token",)
    readonly_fields = ("id", "jti", "user", "created_at", "expires_at")


class HardenedBlacklistedTokenAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    """Superuser-only read-only audit view for revoked JWT tokens."""

    superuser_only = True
    read_only_admin = True
    allow_delete = False
    list_display = ("id", "token_jti", "token_user", "blacklisted_at")
    search_fields = ("token__jti", "token__user__email")
    ordering = ("-blacklisted_at",)
    readonly_fields = ("id", "token_jti", "token_user", "blacklisted_at")
    exclude = ("token",)

    @admin.display(description="Token JTI")
    def token_jti(self, obj):
        return getattr(obj.token, "jti", "")

    @admin.display(description="User")
    def token_user(self, obj):
        return getattr(obj.token, "user", None)


def harden_default_admin_site() -> None:
    """
    Applies fail-closed site access rules, disables global bulk delete,
    unregisters unused Group model, and replaces SimpleJWT token admins so raw
    JWT token strings are never exposed in Django Admin.
    """
    admin.site.site_header = "MADARASATUL AL-IMAAM — Administration"
    admin.site.site_title = "AL-IMAAMA Admin"
    admin.site.index_title = "Authorized Staff Administration"
    admin.site.has_permission = lambda request: is_active_admin_staff(getattr(request, "user", None))

    try:
        admin.site.disable_action("delete_selected")
    except Exception:
        pass

    if Group in admin.site._registry:
        admin.site.unregister(Group)

    try:
        from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

        if OutstandingToken in admin.site._registry:
            admin.site.unregister(OutstandingToken)
        admin.site.register(OutstandingToken, HardenedOutstandingTokenAdmin)

        if BlacklistedToken in admin.site._registry:
            admin.site.unregister(BlacklistedToken)
        admin.site.register(BlacklistedToken, HardenedBlacklistedTokenAdmin)
    except Exception:
        pass
