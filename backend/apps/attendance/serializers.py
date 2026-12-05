"""
Serializers for Attendance Module (Stage 3.8).
"""

from rest_framework import exceptions, serializers
from apps.accounts.rbac import get_active_teacher_profile, is_teacher_assigned_to_classroom
from apps.attendance.models import AttendanceRecord


class AttendanceRecordSerializer(serializers.ModelSerializer):
    student_name = serializers.ReadOnlyField(source="student.full_name")
    student_admission_number = serializers.ReadOnlyField(source="student.admission_number")
    classroom_name = serializers.ReadOnlyField(source="classroom.name")

    class Meta:
        model = AttendanceRecord
        fields = [
            "id",
            "student",
            "student_name",
            "student_admission_number",
            "classroom",
            "classroom_name",
            "teacher",
            "date",
            "status",
            "excused_reason",
            "recorded_at",
            "updated_at",
        ]
        read_only_fields = ["id", "recorded_at", "updated_at"]

    def validate(self, attrs):
        request = self.context.get("request")
        user = getattr(request, "user", None) if request else None

        student = attrs.get("student") or (self.instance.student if self.instance else None)
        classroom = attrs.get("classroom") or (self.instance.classroom if self.instance else None)
        status_val = attrs.get("status") or (self.instance.status if self.instance else None)

        if user and getattr(user, "role", None) == "TEACHER":
            # Teachers cannot mark attendance as Excused (Administrative privilege only)
            if status_val == "Excused":
                raise serializers.ValidationError(
                    {"status": "Teachers are not authorized to mark attendance as Excused."}
                )

            teacher_obj = get_active_teacher_profile(user)
            if not teacher_obj:
                raise exceptions.PermissionDenied(
                    "Active teacher profile is not linked to this user account."
                )

            # Object-level check: teacher must be assigned to classroom
            if not is_teacher_assigned_to_classroom(user, classroom):
                raise exceptions.PermissionDenied(
                    "Access denied: You are not assigned to record attendance for this classroom."
                )

            if student and classroom and student.classroom_id != classroom.id:
                raise exceptions.PermissionDenied(
                    "Access denied: Selected student is not enrolled in the authorized classroom."
                )

            # Force teacher to match authenticated teacher profile (never trust client input)
            attrs["teacher"] = teacher_obj

        # Validate that student belongs to classroom (without leaking another class's student PII)
        if student and classroom and student.classroom_id != classroom.id:
            raise serializers.ValidationError(
                {"student": "Selected student is not enrolled in the specified classroom."}
            )

        return attrs

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret["studentId"] = str(instance.student_id)
        ret["studentAdmissionNumber"] = instance.student.admission_number if instance.student else ""
        ret["studentName"] = instance.student.full_name if instance.student else ""
        ret["classId"] = str(instance.classroom_id)
        ret["className"] = instance.classroom.name if instance.classroom else ""
        ret["excusedReason"] = ret.get("excused_reason")
        return ret
