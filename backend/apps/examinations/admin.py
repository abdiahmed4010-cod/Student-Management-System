"""
Hardened Django Admin Configuration for Examination Models (Phase 2 / DEP-11).
"""

from django.contrib import admin

from apps.examinations.models import Examination, ExaminationMark, ExaminationStudentSummary
from config.admin_security import RBACModelAdminMixin


@admin.register(Examination)
class ExaminationAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "examinations"
    allow_delete = False

    list_display = ("exam_name", "exam_type", "classroom", "subject", "academic_year", "term", "max_marks")
    list_filter = ("academic_year", "term", "exam_type", "classroom")
    search_fields = ("exam_name", "classroom__name", "subject__name")
    ordering = ("-recorded_date",)
    readonly_fields = ("id", "created_at", "updated_at")


@admin.register(ExaminationMark)
class ExaminationMarkAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "examinations"
    allow_delete = False

    list_display = ("examination", "student", "subject", "score", "recorded_by", "updated_at")
    list_filter = ("examination__academic_year", "subject")
    search_fields = ("student__admission_number", "student__full_name", "examination__exam_name")
    readonly_fields = ("id", "recorded_by", "created_at", "updated_at")


@admin.register(ExaminationStudentSummary)
class ExaminationStudentSummaryAdmin(RBACModelAdminMixin, admin.ModelAdmin):
    rbac_module = "examinations"
    read_only_admin = True
    allow_delete = False

    list_display = ("examination", "student", "activity_score", "total_score", "updated_at")
    list_filter = ("examination__academic_year",)
    search_fields = ("student__admission_number", "student__full_name")
    readonly_fields = ("id", "examination", "student", "activity_score", "total_score", "created_at", "updated_at")
