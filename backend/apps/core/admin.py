"""
Hardened Django Admin Configuration for Core Singleton SystemSetting (Phase 2 / DEP-11).
"""

from django.contrib import admin

from apps.core.models import SystemSetting
from config.admin_security import RBACModelAdminMixin


@admin.register(SystemSetting)
class SystemSettingAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "settings"
    allow_delete = False

    list_display = ("institution_name", "academic_year", "current_term", "currency_symbol", "updated_at")
    readonly_fields = ("id", "updated_at")

    def has_add_permission(self, request):
        if SystemSetting.objects.exists():
            return False
        return super().has_add_permission(request)
