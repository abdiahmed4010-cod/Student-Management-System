"""
Views for Attendance Module (Stage 3.8).
"""

import uuid
from django.db import models, transaction
from rest_framework import exceptions, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from apps.academics.models import Classroom
from apps.accounts.permissions import HasModulePermission
from apps.accounts.rbac import (
    get_active_teacher_profile,
    get_scoped_classrooms_queryset,
    is_teacher_assigned_to_classroom,
)
from apps.attendance.models import AttendanceRecord
from apps.attendance.serializers import AttendanceRecordSerializer
from apps.students.models import Student


class AttendanceViewSet(viewsets.ModelViewSet):
    module_name = "attendance"
    permission_classes = [HasModulePermission]
    serializer_class = AttendanceRecordSerializer
    queryset = AttendanceRecord.objects.select_related("student", "classroom", "teacher").all()

    def get_queryset(self):
        qs = super().get_queryset()
        user = self.request.user
        role = getattr(user, "role", None)
        if role == "TEACHER":
            teacher = get_active_teacher_profile(user)
            if not teacher:
                return qs.none()
            scoped_class_ids = get_scoped_classrooms_queryset(user).values("id")
            qs = qs.filter(
                classroom_id__in=scoped_class_ids,
                student__classroom_id__in=scoped_class_ids,
            ).distinct()
        elif role != "ADMIN":
            return qs.none()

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
        date = self.request.query_params.get("date")
        if date:
            qs = qs.filter(date=date)
        start_date = self.request.query_params.get("start_date") or self.request.query_params.get("startDate")
        if start_date:
            qs = qs.filter(date__gte=start_date)
        end_date = self.request.query_params.get("end_date") or self.request.query_params.get("endDate")
        if end_date:
            qs = qs.filter(date__lte=end_date)
        month = self.request.query_params.get("month")
        if month:
            qs = qs.filter(date__startswith=month)
        student_id = self.request.query_params.get("student_id") or self.request.query_params.get("studentId")
        if student_id:
            try:
                uuid.UUID(str(student_id))
                qs = qs.filter(student_id=student_id)
            except (ValueError, AttributeError):
                qs = qs.filter(student__admission_number=student_id)
        return qs

    def _assert_teacher_attendance_boundary(self, classroom, student, status_val):
        user = self.request.user
        role = getattr(user, "role", None)
        if role == "ADMIN":
            return getattr(user, "teacher", None)
        if role != "TEACHER":
            raise exceptions.PermissionDenied("Invalid or unrecognized account role.")
        active_teacher = get_active_teacher_profile(user)
        if not active_teacher:
            raise exceptions.PermissionDenied("Active teacher profile is not linked to this user account.")
        if status_val == "Excused":
            raise exceptions.PermissionDenied("Teachers are not authorized to mark attendance as Excused.")
        if not is_teacher_assigned_to_classroom(user, classroom):
            raise exceptions.PermissionDenied("Access denied: You are not assigned to record attendance for this classroom.")
        if student and classroom and student.classroom_id != classroom.id:
            raise exceptions.PermissionDenied("Access denied: Student is not enrolled in your assigned classroom.")
        return active_teacher

    def perform_create(self, serializer):
        classroom = serializer.validated_data.get("classroom")
        student = serializer.validated_data.get("student")
        status_val = serializer.validated_data.get("status")
        if self.request.user.role == "TEACHER":
            active_teacher = self._assert_teacher_attendance_boundary(classroom, student, status_val)
            serializer.save(teacher=active_teacher)
        else:
            serializer.save()

    def perform_update(self, serializer):
        classroom = serializer.validated_data.get("classroom") or serializer.instance.classroom
        student = serializer.validated_data.get("student") or serializer.instance.student
        status_val = serializer.validated_data.get("status") or serializer.instance.status
        if self.request.user.role == "TEACHER":
            active_teacher = self._assert_teacher_attendance_boundary(classroom, student, status_val)
            serializer.save(teacher=active_teacher)
        else:
            serializer.save()

    @action(detail=False, methods=["post"], url_path="batch")
    def batch(self, request):
        class_id = request.data.get("classId") or request.data.get("class_id")
        date = request.data.get("date")
        status_map = request.data.get("studentStatusMap", {})
        excused_reasons = request.data.get("excusedReasons") or request.data.get("excused_reasons") or {}

        if not class_id or not date:
            return Response({"error": "classId and date are required"}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(status_map, dict) or not status_map:
            return Response({"error": "studentStatusMap must be a non-empty object."}, status=status.HTTP_400_BAD_REQUEST)

        from django.conf import settings as django_settings
        max_batch = getattr(django_settings, "API_MAX_BULK_BATCH_SIZE", 500)
        if len(status_map) > max_batch:
            return Response(
                {"error": f"Attendance batch exceeds maximum size of {max_batch} students."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            uuid.UUID(str(class_id))
        except (ValueError, AttributeError):
            return Response({"error": "Invalid classId."}, status=status.HTTP_400_BAD_REQUEST)

        classroom = Classroom.objects.filter(id=class_id).first()
        if not classroom:
            return Response({"error": "Classroom not found."}, status=status.HTTP_404_NOT_FOUND)

        is_teacher = getattr(request.user, "role", None) == "TEACHER"
        if is_teacher:
            teacher_obj = get_active_teacher_profile(request.user)
            if not teacher_obj:
                return Response(
                    {"error": "Active teacher profile is not linked to this user account."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            if not is_teacher_assigned_to_classroom(request.user, classroom):
                return Response(
                    {"error": "Access denied: You are not assigned to record attendance for this classroom."},
                    status=status.HTTP_403_FORBIDDEN,
                )
            for _s_id, stat in status_map.items():
                if stat == "Excused":
                    return Response(
                        {"error": "Teachers are not authorized to mark attendance as Excused."},
                        status=status.HTTP_403_FORBIDDEN,
                    )
        else:
            teacher_obj = getattr(request.user, "teacher", None)

        # Validate EVERY student in the batch BEFORE writing ANY row (atomic all-or-nothing; zero PII leak)
        validated_rows = []
        valid_statuses = {"Present", "Absent", "Excused"}
        for student_id, stat in status_map.items():
            if stat not in valid_statuses:
                return Response(
                    {"error": f"Invalid attendance status '{stat}'."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            student = None
            try:
                uuid.UUID(str(student_id))
                student = Student.objects.filter(id=student_id).first()
            except (ValueError, AttributeError):
                student = None
            if student is None:
                student = Student.objects.filter(admission_number=student_id).first()

            if not student or student.classroom_id != classroom.id:
                return Response(
                    {"error": "One or more selected students are not enrolled in the authorized classroom."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            validated_rows.append((student, stat))

        with transaction.atomic():
            saved_count = 0
            for student, stat in validated_rows:
                defaults = {
                    "classroom_id": classroom.id,
                    "status": stat,
                    "teacher": teacher_obj,
                }
                reason = excused_reasons.get(str(student.id)) or excused_reasons.get(student.admission_number)
                if reason is not None:
                    defaults["excused_reason"] = reason if stat == "Excused" else None
                elif stat != "Excused":
                    defaults["excused_reason"] = None

                AttendanceRecord.objects.update_or_create(
                    student=student,
                    date=date,
                    defaults=defaults,
                )
                saved_count += 1

        return Response({"success": True, "count": saved_count})

    @action(detail=False, methods=["get"], url_path="sessions")
    def sessions(self, request):
        qs = self.get_queryset()
        sessions_map = {}
        for rec in qs:
            key = f"{rec.classroom_id}_{rec.date}"
            if key not in sessions_map:
                sessions_map[key] = {
                    "classId": str(rec.classroom_id),
                    "className": rec.classroom.name if rec.classroom else "",
                    "date": str(rec.date),
                    "totalStudents": 0,
                    "presentCount": 0,
                    "absentCount": 0,
                    "excusedCount": 0,
                }
            sessions_map[key]["totalStudents"] += 1
            if rec.status == "Present":
                sessions_map[key]["presentCount"] += 1
            elif rec.status == "Absent":
                sessions_map[key]["absentCount"] += 1
            elif rec.status == "Excused":
                sessions_map[key]["excusedCount"] += 1

        return Response(list(sessions_map.values()))
