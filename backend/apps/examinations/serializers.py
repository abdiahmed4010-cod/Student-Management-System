"""
Serializers for Examinations and Marks (Stage 3.8).
"""

from decimal import Decimal
from rest_framework import exceptions, serializers
from apps.accounts.rbac import (
    get_active_teacher_profile,
    is_teacher_assigned_to_classroom,
    is_teacher_assigned_to_subject,
)
from apps.examinations.models import Examination, ExaminationMark, ExaminationStudentSummary


class ExaminationMarkSerializer(serializers.ModelSerializer):
    student_admission_number = serializers.ReadOnlyField(source="student.admission_number")
    student_name = serializers.ReadOnlyField(source="student.full_name")
    subject_name = serializers.ReadOnlyField(source="subject.name")
    exam_type = serializers.ReadOnlyField(source="examination.exam_type")
    exam_name = serializers.ReadOnlyField(source="examination.exam_name")
    academic_year = serializers.ReadOnlyField(source="examination.academic_year")

    class Meta:
        model = ExaminationMark
        fields = [
            "id",
            "examination",
            "student",
            "student_admission_number",
            "student_name",
            "subject",
            "subject_name",
            "exam_type",
            "exam_name",
            "academic_year",
            "score",
            "recorded_by",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret["studentId"] = str(instance.student_id)
        ret["subjectId"] = str(instance.subject_id)
        ret["examType"] = instance.examination.exam_type
        ret["examName"] = instance.examination.exam_name or ""
        ret["academicYear"] = instance.examination.academic_year
        ret["score"] = float(instance.score)
        return ret


class ExaminationSerializer(serializers.ModelSerializer):
    classroom_name = serializers.ReadOnlyField(source="classroom.name")
    subject_name = serializers.ReadOnlyField(source="subject.name", default=None)
    marks = ExaminationMarkSerializer(many=True, read_only=True)

    class Meta:
        model = Examination
        fields = [
            "id",
            "classroom",
            "classroom_name",
            "subject",
            "subject_name",
            "exam_type",
            "exam_name",
            "academic_year",
            "max_marks",
            "term",
            "recorded_date",
            "marks",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "term", "created_at", "updated_at"]
        validators = []

    def validate(self, attrs):
        classroom = attrs.get("classroom") or getattr(self.instance, "classroom", None)
        subject = attrs.get("subject") or getattr(self.instance, "subject", None)
        exam_type = attrs.get("exam_type") or getattr(self.instance, "exam_type", None)
        academic_year = attrs.get("academic_year") or getattr(self.instance, "academic_year", None)
        exam_name = attrs.get("exam_name") if "exam_name" in attrs else getattr(self.instance, "exam_name", "")

        if not subject:
            raise serializers.ValidationError({"subject": "Subject is required for an examination."})

        if classroom and subject.classroom_id != classroom.id:
            raise serializers.ValidationError({"subject": "Selected subject does not belong to the selected class."})

        request = self.context.get("request")
        user = getattr(request, "user", None) if request else None
        if user and getattr(user, "role", None) == "TEACHER":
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

        cleaned_name = (exam_name or "").strip()
        if exam_type == "Other":
            if not cleaned_name:
                raise serializers.ValidationError({"exam_name": "Examination Name is required for Other Examination."})
            attrs["exam_name"] = cleaned_name
        else:
            attrs["exam_name"] = ""
            cleaned_name = ""

        if attrs.get("max_marks") is None and subject is not None and getattr(self.instance, "max_marks", None) is None:
            attrs["max_marks"] = Decimal(str(subject.max_marks))

        if classroom and subject and exam_type and academic_year:
            dup_qs = Examination.objects.filter(
                classroom=classroom,
                subject=subject,
                exam_type=exam_type,
                academic_year=academic_year,
                exam_name=cleaned_name,
            )
            if self.instance:
                dup_qs = dup_qs.exclude(pk=self.instance.pk)
            if dup_qs.exists():
                raise serializers.ValidationError(
                    "An examination already exists for this class, subject, academic year, examination type, and name."
                )

        return attrs

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret["classId"] = str(instance.classroom_id)
        ret["subjectId"] = str(instance.subject_id) if instance.subject_id else None
        ret["subjectName"] = instance.subject.name if instance.subject_id else None
        ret["examType"] = instance.exam_type
        ret["examName"] = instance.exam_name or ""
        ret["academicYear"] = instance.academic_year
        ret["maxMarks"] = (
            float(instance.max_marks)
            if instance.max_marks is not None
            else (float(instance.subject.max_marks) if instance.subject_id else None)
        )
        ret["recordedDate"] = str(instance.recorded_date)
        return ret
