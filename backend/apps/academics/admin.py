"""
Hardened Django Admin Configuration for Academics Models (Phase 2 / DEP-11).

Enforces:
- AcademicYear lifecycle protections (immutable COMPLETED years, no deletion of
  current or referenced years, no bulk queryset delete bypassing validate_can_delete).
- RBAC-gated staff access across Teacher, Classroom, Subject, and AcademicYear.
"""

from django.contrib import admin
from django.core.exceptions import PermissionDenied

from apps.academics.models import AcademicYear, Classroom, Subject, Teacher
from config.admin_security import RBACModelAdminMixin


@admin.register(AcademicYear)
class AcademicYearAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "settings"
    extra_view_modules = ("classes",)
    allow_delete = True

    list_display = ("name", "start_date", "end_date", "status", "is_current", "updated_at")
    list_filter = ("status", "is_current")
    search_fields = ("name",)
    ordering = ("-start_date",)
    readonly_fields = ("id", "is_current_slot", "created_at", "updated_at")
    fields = ("id", "name", "start_date", "end_date", "status", "is_current", "created_at", "updated_at")

    def has_change_permission(self, request, obj=None):
        if not super().has_change_permission(request, obj):
            return False
        if obj is not None and obj.status == "COMPLETED":
            return False
        return True

    def has_delete_permission(self, request, obj=None):
        if not super().has_delete_permission(request, obj):
            return False
        if obj is not None and (obj.is_current or any(obj.dependency_counts().values())):
            return False
        return True

    def delete_model(self, request, obj):
        if obj.is_current or any(obj.dependency_counts().values()):
            raise PermissionDenied("Current or referenced academic years cannot be deleted.")
        obj.delete()

    def delete_queryset(self, request, queryset):
        # Always invoke per-instance delete() so validate_can_delete() & mutex locks run
        for obj in queryset:
            self.delete_model(request, obj)


@admin.register(Teacher)
class TeacherAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "teachers"
    allow_delete = False

    list_display = ("teacher_code", "full_name", "account_status", "specialization", "joined_date")
    list_filter = ("account_status", "joined_date")
    search_fields = ("teacher_code", "full_name", "email")
    ordering = ("full_name",)
    readonly_fields = ("id", "teacher_code", "created_at", "updated_at")


@admin.register(Classroom)
class ClassroomAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "classes"
    allow_delete = False

    list_display = ("name", "section", "academic_year", "teacher", "capacity")
    list_filter = ("academic_year",)
    search_fields = ("name", "section", "academic_year")
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(Subject)
class SubjectAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "subjects"
    allow_delete = False

    list_display = ("code", "name", "classroom", "max_marks")
    list_filter = ("classroom",)
    search_fields = ("code", "name")
    readonly_fields = ("id", "created_at", "updated_at")
