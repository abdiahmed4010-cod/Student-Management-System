"""
Views for Academics: Classrooms, Subjects, Teachers (Stage 3.8).
"""

import uuid
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from apps.accounts.permissions import CanManageAcademicYears, HasModulePermission
from apps.accounts.rbac import (
    get_scoped_classrooms_queryset,
    get_scoped_subjects_queryset,
    get_scoped_teachers_queryset,
)
from apps.academics.models import (
    AcademicYear,
    Classroom,
    Subject,
    Teacher,
    close_academic_year,
    set_current_academic_year,
)
from apps.academics.serializers import (
    AcademicYearSerializer,
    ClassroomSerializer,
    SubjectSerializer,
    TeacherSerializer,
)


class ClassroomViewSet(viewsets.ModelViewSet):
    module_name = "classes"
    permission_classes = [HasModulePermission]
    serializer_class = ClassroomSerializer
    queryset = Classroom.objects.select_related("teacher").all()

    def get_queryset(self):
        user = self.request.user
        qs = get_scoped_classrooms_queryset(user).select_related("teacher")
        academic_year = self.request.query_params.get("academic_year") or self.request.query_params.get("academicYear")
        if academic_year:
            qs = qs.filter(academic_year=academic_year.strip())
        return qs

    @action(detail=False, methods=["get"], url_path="academic-years")
    def academic_years(self, request):
        from apps.core.models import SystemSetting
        scoped_classes = get_scoped_classrooms_queryset(request.user)
        years = set(scoped_classes.values_list("academic_year", flat=True).distinct())
        if getattr(request.user, "role", None) == "ADMIN":
            years.update(AcademicYear.objects.values_list("name", flat=True).distinct())
        setting = SystemSetting.objects.first()
        active_year = None
        curr_ay = AcademicYear.objects.filter(is_current=True).first()
        if curr_ay:
            active_year = curr_ay.name
        elif setting and setting.academic_year:
            active_year = setting.academic_year
        if active_year:
            years.add(active_year)
        sorted_years = sorted([y for y in years if y], reverse=True)
        return Response({
            "academic_years": sorted_years,
            "active_year": active_year or (sorted_years[0] if sorted_years else "2026-2027")
        })


class SubjectViewSet(viewsets.ModelViewSet):
    module_name = "subjects"
    permission_classes = [HasModulePermission]
    serializer_class = SubjectSerializer
    queryset = Subject.objects.select_related("classroom").all()

    def get_queryset(self):
        qs = get_scoped_subjects_queryset(self.request.user)
        class_id = self.request.query_params.get("class_id") or self.request.query_params.get("classId")
        if class_id:
            try:
                uuid.UUID(str(class_id))
                qs = qs.filter(classroom_id=class_id)
            except (ValueError, AttributeError):
                return qs.none()
        academic_year = self.request.query_params.get("academic_year") or self.request.query_params.get("academicYear")
        if academic_year:
            qs = qs.filter(classroom__academic_year=academic_year.strip())
        return qs


class TeacherViewSet(viewsets.ModelViewSet):
    module_name = "teachers"
    permission_classes = [HasModulePermission]
    serializer_class = TeacherSerializer
    queryset = Teacher.objects.prefetch_related("class_assignments", "subject_assignments").all()

    def get_queryset(self):
        return get_scoped_teachers_queryset(self.request.user).prefetch_related(
            "class_assignments", "subject_assignments"
        )


def _extract_validation_detail(error) -> str:
    if isinstance(error, ValidationError):
        if hasattr(error, "message_dict") and error.message_dict:
            first_msgs = next(iter(error.message_dict.values()))
            if isinstance(first_msgs, list) and first_msgs:
                return str(first_msgs[0])
            return str(first_msgs)
        if hasattr(error, "messages") and error.messages:
            return str(error.messages[0])
    if isinstance(error, AcademicYear.DoesNotExist):
        return "The specified replacement academic year does not exist."
    return "Invalid academic year operation."


class AcademicYearViewSet(viewsets.ModelViewSet):
    permission_classes = [CanManageAcademicYears]
    serializer_class = AcademicYearSerializer
    queryset = AcademicYear.objects.all().order_by("-start_date", "-created_at")

    def update(self, request, *args, **kwargs):
        instance = self.get_object()
        if instance.status == "COMPLETED":
            return Response(
                {
                    "detail": "A closed (COMPLETED) academic year is archived and cannot be edited.",
                    "code": "closed_academic_year_immutable",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        return super().update(request, *args, **kwargs)

    @action(detail=False, methods=["get"], url_path="current")
    def current(self, request):
        year = AcademicYear.objects.filter(is_current=True).first()
        if not year:
            year = AcademicYear.objects.filter(status="ACTIVE").first() or AcademicYear.objects.first()
        if not year:
            return Response({"detail": "No academic year found."}, status=status.HTTP_404_NOT_FOUND)
        serializer = self.get_serializer(year)
        return Response(serializer.data)

    @action(detail=True, methods=["post"], url_path="set-current")
    def set_current(self, request, pk=None):
        instance = self.get_object()
        try:
            updated = set_current_academic_year(instance.pk)
        except ValidationError as error:
            return Response(
                {
                    "detail": _extract_validation_detail(error),
                    "code": "closed_academic_year",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = self.get_serializer(updated)
        return Response(serializer.data)

    @action(detail=True, methods=["post"], url_path="close")
    def close(self, request, pk=None):
        instance = self.get_object()
        replacement_id = request.data.get("replacement_year_id") or request.data.get("replacementYearId")
        try:
            instance = close_academic_year(instance.pk, replacement_id)
        except (ValidationError, AcademicYear.DoesNotExist, ValueError) as error:
            return Response(
                {
                    "detail": _extract_validation_detail(error),
                    "code": "replacement_year_required" if not replacement_id else "invalid_replacement_year",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = self.get_serializer(instance)
        return Response(serializer.data)

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()
        dependency_counts = instance.dependency_counts()
        is_current = bool(instance.is_current)
        if is_current or any(dependency_counts.values()):
            return Response(
                {
                    "detail": f"Cannot delete Academic Year '{instance.name}' while it is current or referenced by existing records.",
                    "code": "academic_year_has_dependencies",
                    "is_current": is_current,
                    "dependency_counts": dependency_counts,
                    "classes_count": dependency_counts["classrooms"],
                    "examinations_count": dependency_counts["examinations"],
                    "monthly_fee_structures_count": dependency_counts["monthly_fee_structures"],
                    "promotions_count": dependency_counts["promotion_history"],
                    "system_settings_count": dependency_counts["system_settings"],
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response(
                {
                    "detail": f"Cannot delete Academic Year '{instance.name}' while it is current or referenced by existing records.",
                    "code": "academic_year_has_dependencies",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

