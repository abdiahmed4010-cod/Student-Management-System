"""
Hardened Django Admin Configuration for Student & Promotion Models (Phase 2 / DEP-11).

Minimizes PII exposure in list displays (omitting date_of_birth and parent_phone from
list views) and preserves historical PromotionHistory records as strictly read-only.
"""

from django.contrib import admin

from apps.students.models import PromotionHistory, Student
from config.admin_security import RBACModelAdminMixin


@admin.register(Student)
class StudentAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "students"
    allow_delete = False

    list_display = ("admission_number", "full_name", "classroom", "status", "registration_date")
    list_filter = ("status", "classroom", "gender")
    search_fields = ("admission_number", "full_name")
    ordering = ("admission_number",)
    readonly_fields = ("id", "admission_number", "created_at", "updated_at")


@admin.register(PromotionHistory)
class PromotionHistoryAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "students"
    read_only_admin = True
    allow_delete = False

    list_display = (
        "student",
        "previous_classroom",
        "new_classroom",
        "academic_year",
        "promoted_date",
        "promoted_by",
    )
    list_filter = ("academic_year", "promoted_date")
    search_fields = ("student__admission_number", "student__full_name", "academic_year")
    readonly_fields = (
        "id",
        "student",
        "previous_classroom",
        "new_classroom",
        "academic_year",
        "promoted_date",
        "promoted_by",
        "created_at",
    )
