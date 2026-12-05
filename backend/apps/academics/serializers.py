"""
Serializers for Academics: Classrooms, Subjects, Teachers (Stage 3.8).
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import models, transaction
from rest_framework import serializers
from apps.academics.models import (
    AcademicYear,
    Classroom,
    Subject,
    Teacher,
    TeacherClassAssignment,
    TeacherSubjectAssignment,
)


class ClassroomSerializer(serializers.ModelSerializer):
    teacher_name = serializers.ReadOnlyField(source="teacher.full_name")

    class Meta:
        model = Classroom
        fields = [
            "id",
            "name",
            "section",
            "room",
            "capacity",
            "academic_year",
            "teacher",
            "teacher_name",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def to_internal_value(self, data):
        data = data.copy() if hasattr(data, "copy") else dict(data)
        if "academicYear" in data and "academic_year" not in data:
            data["academic_year"] = data.pop("academicYear")
        if "teacherId" in data and "teacher" not in data:
            val = data.pop("teacherId")
            data["teacher"] = val if val else None
        elif "teacher" in data and data["teacher"] == "":
            data["teacher"] = None
        return super().to_internal_value(data)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret["academicYear"] = ret.get("academic_year")
        ret["teacherId"] = str(instance.teacher_id) if instance.teacher_id else None
        return ret


class SubjectSerializer(serializers.ModelSerializer):
    classroom_name = serializers.ReadOnlyField(source="classroom.name")

    class Meta:
        model = Subject
        fields = [
            "id",
            "classroom",
            "classroom_name",
            "name",
            "code",
            "max_marks",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret["classId"] = str(instance.classroom_id) if instance.classroom_id else None
        ret["maxMarks"] = ret.get("max_marks")
        return ret


class TeacherSerializer(serializers.ModelSerializer):
    assigned_class_ids = serializers.PrimaryKeyRelatedField(
        queryset=Classroom.objects.all(), many=True, required=False, write_only=True
    )
    assigned_subject_ids = serializers.PrimaryKeyRelatedField(
        queryset=Subject.objects.all(), many=True, required=False, write_only=True
    )

    class Meta:
        model = Teacher
        fields = [
            "id",
            "teacher_code",
            "full_name",
            "email",
            "phone",
            "account_status",
            "specialization",
            "joined_date",
            "assigned_class_ids",
            "assigned_subject_ids",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "teacher_code", "created_at", "updated_at"]

    def get_assigned_class_ids(self, obj):
        return [str(cid) for cid in obj.class_assignments.values_list("classroom_id", flat=True)]

    def get_assigned_subject_ids(self, obj):
        return [str(sid) for sid in obj.subject_assignments.values_list("subject_id", flat=True)]

    @transaction.atomic
    def create(self, validated_data):
        classrooms = validated_data.pop("assigned_class_ids", [])
        subjects = validated_data.pop("assigned_subject_ids", [])
        teacher = Teacher.objects.create(**validated_data)
        from apps.academics.models import TeacherClassAssignment, TeacherSubjectAssignment

        TeacherClassAssignment.objects.bulk_create(
            [TeacherClassAssignment(teacher=teacher, classroom=classroom) for classroom in classrooms]
        )
        TeacherSubjectAssignment.objects.bulk_create(
            [TeacherSubjectAssignment(teacher=teacher, subject=subject) for subject in subjects]
        )
        return teacher

    @transaction.atomic
    def update(self, instance, validated_data):
        classrooms = validated_data.pop("assigned_class_ids", None)
        subjects = validated_data.pop("assigned_subject_ids", None)
        teacher = super().update(instance, validated_data)
        from apps.academics.models import TeacherClassAssignment, TeacherSubjectAssignment

        if classrooms is not None:
            TeacherClassAssignment.objects.filter(teacher=teacher).delete()
            TeacherClassAssignment.objects.bulk_create(
                [TeacherClassAssignment(teacher=teacher, classroom=classroom) for classroom in classrooms]
            )
        if subjects is not None:
            TeacherSubjectAssignment.objects.filter(teacher=teacher).delete()
            TeacherSubjectAssignment.objects.bulk_create(
                [TeacherSubjectAssignment(teacher=teacher, subject=subject) for subject in subjects]
            )
        return teacher

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret["assigned_class_ids"] = self.get_assigned_class_ids(instance)
        ret["assigned_subject_ids"] = self.get_assigned_subject_ids(instance)
        ret["teacherCode"] = ret.get("teacher_code")
        ret["fullName"] = ret.get("full_name")
        ret["accountStatus"] = ret.get("account_status")
        ret["assignedClassIds"] = self.get_assigned_class_ids(instance)
        ret["assignedSubjectIds"] = self.get_assigned_subject_ids(instance)
        return ret


class AcademicYearSerializer(serializers.ModelSerializer):
    classes_count = serializers.SerializerMethodField()
    examinations_count = serializers.SerializerMethodField()

    class Meta:
        model = AcademicYear
        fields = [
            "id",
            "name",
            "start_date",
            "end_date",
            "status",
            "is_current",
            "classes_count",
            "examinations_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "classes_count", "examinations_count", "created_at", "updated_at"]

    def get_classes_count(self, obj):
        return Classroom.objects.filter(academic_year=obj.name).count()

    def get_examinations_count(self, obj):
        from apps.examinations.models import Examination
        return Examination.objects.filter(academic_year=obj.name).count()

    def to_internal_value(self, data):
        data = data.copy() if hasattr(data, "copy") else dict(data)
        if hasattr(data, "getlist"):
            if "startDate" in data and "start_date" not in data:
                data["start_date"] = data.get("startDate")
            if "endDate" in data and "end_date" not in data:
                data["end_date"] = data.get("endDate")
            if "isCurrent" in data and "is_current" not in data:
                val = data.get("isCurrent")
                data["is_current"] = str(val).lower() in ("true", "1")
        else:
            if "startDate" in data and "start_date" not in data:
                data["start_date"] = data.pop("startDate")
            if "endDate" in data and "end_date" not in data:
                data["end_date"] = data.pop("endDate")
            if "isCurrent" in data and "is_current" not in data:
                data["is_current"] = data.pop("isCurrent")
        return super().to_internal_value(data)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        ret["startDate"] = str(ret.get("start_date") or "")
        ret["endDate"] = str(ret.get("end_date") or "")
        ret["isCurrent"] = bool(ret.get("is_current"))
        ret["classesCount"] = ret.get("classes_count", 0)
        ret["examinationsCount"] = ret.get("examinations_count", 0)
        return ret

    def validate_name(self, value):
        cleaned = (value or "").strip()
        if not cleaned:
            raise serializers.ValidationError("Academic year name is required.")
        dup_qs = AcademicYear.objects.filter(name__iexact=cleaned)
        if self.instance:
            dup_qs = dup_qs.exclude(pk=self.instance.pk)
        if dup_qs.exists():
            raise serializers.ValidationError(f"Academic year '{cleaned}' already exists.")
        return cleaned

    def validate(self, attrs):
        if self.instance and self.instance.status == "COMPLETED":
            raise serializers.ValidationError({
                "detail": "A closed (COMPLETED) academic year is archived and cannot be edited.",
                "code": "closed_academic_year_immutable",
            })

        if self.instance and self.instance.is_current:
            if attrs.get("status") == "COMPLETED" or attrs.get("is_current") is False:
                raise serializers.ValidationError({
                    "detail": "The current operating academic year cannot be closed via edit. Use the close endpoint with a replacement year.",
                    "code": "replacement_year_required",
                })

        target_is_current = attrs.get("is_current", getattr(self.instance, "is_current", False))
        target_status = attrs.get("status", getattr(self.instance, "status", "PLANNED"))
        if target_is_current and target_status == "COMPLETED":
            raise serializers.ValidationError({
                "status": "A closed (COMPLETED) academic year cannot be designated as the current operating session.",
            })

        start_date = attrs.get("start_date") or getattr(self.instance, "start_date", None)
        end_date = attrs.get("end_date") or getattr(self.instance, "end_date", None)
        if start_date and end_date:
            if start_date >= end_date:
                raise serializers.ValidationError({"endDate": "End date must be strictly after start date."})
            overlap_qs = AcademicYear.objects.filter(
                models.Q(start_date__lte=end_date) & models.Q(end_date__gte=start_date)
            )
            if self.instance:
                overlap_qs = overlap_qs.exclude(pk=self.instance.pk)
            if overlap_qs.exists():
                raise serializers.ValidationError({"non_field_errors": [f"Academic year date range overlaps with existing academic year '{overlap_qs.first().name}'."]})
        return attrs

    def create(self, validated_data):
        try:
            return super().create(validated_data)
        except DjangoValidationError as error:
            raise serializers.ValidationError(
                getattr(error, "message_dict", None) or error.messages
            ) from error

    def update(self, instance, validated_data):
        try:
            return super().update(instance, validated_data)
        except DjangoValidationError as error:
            raise serializers.ValidationError(
                getattr(error, "message_dict", None) or error.messages
            ) from error

