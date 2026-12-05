"""
Hardened Django Admin Configuration for Attendance Models (Phase 2 / DEP-11).
"""

from django.contrib import admin

from apps.attendance.models import AttendanceRecord
from config.admin_security import RBACModelAdminMixin


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "attendance"
    allow_delete = False

    list_display = ("date", "student", "classroom", "status", "teacher", "recorded_at")
    list_filter = ("status", "date", "classroom")
    search_fields = ("student__admission_number", "student__full_name")
    ordering = ("-date",)
    readonly_fields = ("id", "recorded_at", "updated_at")
