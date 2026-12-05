"""
Views for Examinations and Marks (Stage 3.8).
"""

from decimal import Decimal, InvalidOperation
import uuid
from django.db import models, transaction
from django.db.models import Prefetch, Q
from django.utils import timezone
from rest_framework import exceptions, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.academics.models import Classroom, Subject
from apps.accounts.permissions import HasModulePermission
from apps.accounts.rbac import (
    get_active_teacher_profile,
    get_scoped_classrooms_queryset,
    get_scoped_subjects_queryset,
    is_teacher_assigned_to_classroom,
    is_teacher_assigned_to_subject,
)
from apps.examinations.models import Examination, ExaminationMark
from apps.examinations.serializers import ExaminationMarkSerializer, ExaminationSerializer
from apps.students.models import Student


class ExaminationViewSet(viewsets.ModelViewSet):
    module_name = "examinations"
    permission_classes = [HasModulePermission]
    serializer_class = ExaminationSerializer
    queryset = (
        Examination.objects.select_related("classroom", "subject")
        .prefetch_related("marks__student", "marks__subject")
        .all()
    )

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        if getattr(user, "role", None) == "TEACHER":
            teacher = get_active_teacher_profile(user)
            if not teacher:
                return qs.none()
            scoped_class_ids = get_scoped_classrooms_queryset(user).values("id")
            scoped_subject_ids = get_scoped_subjects_queryset(user).values("id")
            qs = (
                qs.filter(
                    classroom_id__in=scoped_class_ids,
                    subject_id__in=scoped_subject_ids,
                )
                .distinct()
                .prefetch_related(None)
                .prefetch_related(
                    Prefetch(
                        "marks",
                        queryset=ExaminationMark.objects.filter(
                            subject_id__in=scoped_subject_ids,
                            student__classroom_id__in=scoped_class_ids,
                        ).select_related("student", "subject"),
                    )
                )
            )
        elif getattr(user, "role", None) != "ADMIN":
            return qs.none()

        class_id = self.request.query_params.get("class_id") or self.request.query_params.get("classId")
        if class_id:
            try:
                uuid.UUID(str(class_id))
                qs = qs.filter(classroom_id=class_id)
            except (ValueError, AttributeError):
                return qs.none()
        subject_id = self.request.query_params.get("subject_id") or self.request.query_params.get("subjectId")
        if subject_id:
            try:
                uuid.UUID(str(subject_id))
                qs = qs.filter(subject_id=subject_id)
            except (ValueError, AttributeError):
                return qs.none()
        exam_type = self.request.query_params.get("exam_type") or self.request.query_params.get("examType")
        if exam_type:
            qs = qs.filter(exam_type__iexact=exam_type.strip())
        exam_name = self.request.query_params.get("exam_name") or self.request.query_params.get("examName")
        if exam_name is not None and exam_name != "":
            qs = qs.filter(exam_name=exam_name.strip())
        academic_year = self.request.query_params.get("academic_year") or self.request.query_params.get("academicYear")
        if academic_year:
            qs = qs.filter(academic_year=academic_year.strip())
        return qs

    def _assert_teacher_exam_boundary(self, classroom, subject, *, academic_year=None):
        """Enforce active Teacher profile, classroom, subject, and academic-year boundaries."""
        user = self.request.user
        role = getattr(user, "role", None)
        if role == "ADMIN":
            return
        if role != "TEACHER":
            raise exceptions.PermissionDenied("Invalid or unrecognized account role.")
        teacher_obj = get_active_teacher_profile(user)
        if not teacher_obj:
            raise exceptions.PermissionDenied(
                "Active teacher profile is not linked to this user account."
            )
        if not is_teacher_assigned_to_classroom(user, classroom):
            raise exceptions.PermissionDenied(
                "Access denied: You are not assigned to this classroom."
            )
        if not is_teacher_assigned_to_subject(user, classroom, subject):
            raise exceptions.PermissionDenied(
                "Access denied: You are not assigned to teach this subject."
            )
        if academic_year and classroom and classroom.academic_year and str(academic_year).strip() != classroom.academic_year:
            raise exceptions.PermissionDenied(
                "Access denied: Academic year does not match your assigned classroom."
            )

    def perform_create(self, serializer):
        classroom = serializer.validated_data.get("classroom")
        subject = serializer.validated_data.get("subject")
        academic_year = serializer.validated_data.get("academic_year")
        self._assert_teacher_exam_boundary(classroom, subject, academic_year=academic_year)
        serializer.save()

    def perform_update(self, serializer):
        classroom = serializer.validated_data.get("classroom") or serializer.instance.classroom
        subject = serializer.validated_data.get("subject") or serializer.instance.subject
        academic_year = serializer.validated_data.get("academic_year") or serializer.instance.academic_year
        self._assert_teacher_exam_boundary(classroom, subject, academic_year=academic_year)
        serializer.save()

    @action(detail=False, methods=["post"], url_path="save-marks")
    def save_marks(self, request):
        class_id = request.data.get("classId") or request.data.get("class_id")
        subject_id = request.data.get("subjectId") or request.data.get("subject_id")
        exam_type_raw = str(request.data.get("examType") or request.data.get("exam_type") or "Midterm").strip()
        exam_type_map = {
            "midterm": "Midterm",
            "final": "Final",
            "other": "Other",
        }
        exam_type = exam_type_map.get(exam_type_raw.lower(), exam_type_raw)
        exam_name_raw = request.data.get("examName")
        if exam_name_raw is None:
            exam_name_raw = request.data.get("exam_name", "")
        academic_year = (request.data.get("academicYear") or request.data.get("academic_year") or "").strip()
        marks_data = request.data.get("marks", {})

        if isinstance(marks_data, dict):
            from django.conf import settings as django_settings
            max_batch = getattr(django_settings, "API_MAX_BULK_BATCH_SIZE", 500)
            if len(marks_data) > max_batch:
                return Response(
                    {"error": f"Marks batch exceeds maximum size of {max_batch} students."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        if not class_id:
            return Response({"error": "classId is required."}, status=status.HTTP_400_BAD_REQUEST)
        if not subject_id:
            return Response({"error": "subjectId is required for single-subject marks entry."}, status=status.HTTP_400_BAD_REQUEST)
        if not academic_year:
            return Response({"error": "academicYear is required."}, status=status.HTTP_400_BAD_REQUEST)
        if exam_type not in {"Midterm", "Final", "Other"}:
            return Response(
                {"error": "examType must be Midterm, Final, or Other."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        exam_name = (exam_name_raw or "").strip()
        if exam_type == "Other":
            if not exam_name:
                return Response(
                    {"error": "Examination Name is required when Examination Type is Other."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
        else:
            exam_name = ""

        classroom = Classroom.objects.filter(id=class_id).first()
        if not classroom:
            return Response({"error": "Classroom not found."}, status=status.HTTP_404_NOT_FOUND)

        subject = Subject.objects.filter(id=subject_id, classroom=classroom).first()
        if not subject:
            return Response(
                {"error": "Subject not found or does not belong to the selected classroom."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        teacher_obj = get_active_teacher_profile(request.user) if request.user.role == "TEACHER" else getattr(request.user, "teacher", None)
        if request.user.role == "TEACHER":
            self._assert_teacher_exam_boundary(classroom, subject, academic_year=academic_year)

        if not isinstance(marks_data, dict):
            return Response({"error": "marks must be an object keyed by studentId."}, status=status.HTTP_400_BAD_REQUEST)

        effective_max_marks = Decimal(str(subject.max_marks))
        parsed_entries = []

        for student_key, raw_entry in marks_data.items():
            student = None
            try:
                uuid.UUID(str(student_key))
                student = Student.objects.filter(id=student_key).first()
            except (ValueError, AttributeError):
                student = None
            if student is None:
                student = Student.objects.filter(admission_number=student_key).first()
            if not student or student.classroom_id != classroom.id:
                return Response(
                    {"error": f"Student {student_key} does not belong to the selected class."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if isinstance(raw_entry, dict):
                extra_subjects = [
                    k for k in raw_entry.keys()
                    if k not in {str(subject.id), "total", "activity"}
                ]
                if extra_subjects:
                    return Response(
                        {"error": "Single-subject marks entry only accepts marks for the selected subject."},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
                raw_score = raw_entry.get(str(subject.id))
            else:
                raw_score = raw_entry

            if raw_score is None or str(raw_score).strip() == "":
                parsed_entries.append((student, None))
                continue

            try:
                score_val = Decimal(str(raw_score).strip())
            except (InvalidOperation, ValueError):
                return Response(
                    {"error": f"Invalid numeric mark for {student.full_name}."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if score_val < Decimal("0.00"):
                return Response(
                    {"error": f"Negative marks are not allowed ({student.full_name})."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if score_val > effective_max_marks:
                return Response(
                    {
                        "error": (
                            f"Mark ({score_val}) for {student.full_name} exceeds maximum marks "
                            f"({effective_max_marks}) for {subject.name}."
                        )
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            parsed_entries.append((student, score_val))

        # Pre-check historical-mark deletion protection BEFORE writing any rows in the batch
        if request.user.role == "TEACHER":
            existing_exam = Examination.objects.filter(
                classroom=classroom,
                subject=subject,
                exam_type=exam_type,
                academic_year=academic_year,
                exam_name=exam_name,
            ).first()
            if existing_exam:
                blank_students = [st for st, val in parsed_entries if val is None]
                if blank_students:
                    protected_mark = (
                        ExaminationMark.objects.filter(
                            examination=existing_exam,
                            student__in=blank_students,
                            subject=subject,
                        )
                        .select_related("student")
                        .first()
                    )
                    if protected_mark:
                        return Response(
                            {
                                "error": (
                                    f"Teachers are not authorized to delete existing examination marks "
                                    f"({protected_mark.student.full_name}). Historical marks must be preserved."
                                )
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )

        with transaction.atomic():
            exam, _ = Examination.objects.get_or_create(
                classroom=classroom,
                subject=subject,
                exam_type=exam_type,
                academic_year=academic_year,
                exam_name=exam_name,
                defaults={
                    "recorded_date": timezone.now().date(),
                    "max_marks": effective_max_marks,
                },
            )
            if exam.max_marks is None:
                exam.max_marks = effective_max_marks
                exam.save(update_fields=["max_marks", "updated_at"])

            saved_marks = 0
            for student, score_val in parsed_entries:
                if score_val is None:
                    # Check if a mark already exists in database
                    existing_mark = ExaminationMark.objects.filter(
                        examination=exam,
                        student=student,
                        subject=subject,
                    ).first()

                    if existing_mark:
                        if request.user.role == "TEACHER":
                            transaction.set_rollback(True)
                            return Response(
                                {
                                    "error": (
                                        f"Teachers are not authorized to delete existing examination marks "
                                        f"({student.full_name}). Historical marks must be preserved."
                                    )
                                },
                                status=status.HTTP_400_BAD_REQUEST,
                            )
                        # Only administrators with delete permission may delete marks
                        existing_mark.delete()
                    continue

                ExaminationMark.objects.update_or_create(
                    examination=exam,
                    student=student,
                    subject=subject,
                    defaults={
                        "score": score_val,
                        "recorded_by": teacher_obj,
                    },
                )
                saved_marks += 1

        return Response(
            {
                "success": True,
                "recordId": str(exam.id),
                "savedMarks": saved_marks,
                "examination": ExaminationSerializer(exam, context={"request": request}).data,
            }
        )

    @action(detail=False, methods=["get"], url_path="historical")
    def historical(self, request):
        student_id = request.query_params.get("student_id") or request.query_params.get("studentId")
        class_id = request.query_params.get("class_id") or request.query_params.get("classId")
        subject_id = request.query_params.get("subject_id") or request.query_params.get("subjectId")
        exam_type = request.query_params.get("exam_type") or request.query_params.get("examType")
        academic_year = request.query_params.get("academic_year") or request.query_params.get("academicYear")

        marks_qs = ExaminationMark.objects.select_related("examination", "subject", "student").all()
        user_role = getattr(request.user, "role", None)
        if user_role == "TEACHER":
            teacher = get_active_teacher_profile(request.user)
            if not teacher:
                return Response([])
            scoped_class_ids = get_scoped_classrooms_queryset(request.user).values("id")
            scoped_subject_ids = get_scoped_subjects_queryset(request.user).values("id")
            marks_qs = marks_qs.filter(
                examination__classroom_id__in=scoped_class_ids,
                subject_id__in=scoped_subject_ids,
                student__classroom_id__in=scoped_class_ids,
            ).distinct()
        elif user_role != "ADMIN":
            return Response([])

        if student_id:
            try:
                uuid.UUID(str(student_id))
                marks_qs = marks_qs.filter(student_id=student_id)
            except (ValueError, AttributeError):
                marks_qs = marks_qs.filter(student__admission_number=student_id)
        if class_id:
            try:
                uuid.UUID(str(class_id))
                marks_qs = marks_qs.filter(examination__classroom_id=class_id)
            except (ValueError, AttributeError):
                return Response([])
        if subject_id:
            try:
                uuid.UUID(str(subject_id))
                marks_qs = marks_qs.filter(subject_id=subject_id)
            except (ValueError, AttributeError):
                return Response([])
        if exam_type:
            marks_qs = marks_qs.filter(examination__exam_type=exam_type)
        if academic_year:
            marks_qs = marks_qs.filter(examination__academic_year=academic_year.strip())

        serializer = ExaminationMarkSerializer(marks_qs, many=True)
        return Response(serializer.data)
