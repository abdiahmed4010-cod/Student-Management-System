"""
Serializers for Student Registry (Stage 3.8).
"""

from rest_framework import serializers
from apps.academics.models import Classroom
from apps.students.models import Student


class StudentSerializer(serializers.ModelSerializer):
    class_name = serializers.ReadOnlyField(source="classroom.name")

    class Meta:
        model = Student
        fields = [
            "id",
            "admission_number",
            "full_name",
            "gender",
            "date_of_birth",
            "parent_phone",
            "classroom",
            "class_name",
            "registration_date",
            "status",
            "created_at",
            "updated_at",
        ]
        # Admission numbers are assigned by the backend on create and cannot be
        # changed through student registration or edit requests.
        read_only_fields = ["id", "admission_number", "created_at", "updated_at"]

    def to_internal_value(self, data):
        data = data.copy() if hasattr(data, "copy") else dict(data)
        if "fullName" in data and "full_name" not in data:
            data["full_name"] = data.pop("fullName")
        if "dateOfBirth" in data and "date_of_birth" not in data:
            data["date_of_birth"] = data.pop("dateOfBirth")
        if "parentPhone" in data and "parent_phone" not in data:
            data["parent_phone"] = data.pop("parentPhone")
        if "classId" in data and "classroom" not in data:
            data["classroom"] = data.pop("classId")
        if "registrationDate" in data and "registration_date" not in data:
            data["registration_date"] = data.pop("registrationDate")
        return super().to_internal_value(data)

    def to_representation(self, instance):
        ret = super().to_representation(instance)
        request = self.context.get("request")
        is_teacher = bool(request and getattr(getattr(request, "user", None), "role", None) == "TEACHER")
        # Compatibility aliases for frontend
        ret["fullName"] = ret.get("full_name")
        ret["dateOfBirth"] = ret.get("date_of_birth")
        ret["classId"] = str(instance.classroom_id) if instance.classroom_id else None
        ret["registrationDate"] = ret.get("registration_date")
        ret["studentId"] = instance.admission_number
        if is_teacher:
            # Minimize parent personal contact exposure for TEACHER role (DEP-12)
            ret.pop("parent_phone", None)
        else:
            ret["parentPhone"] = ret.get("parent_phone")
        return ret


class PromotionRequestSerializer(serializers.Serializer):
    student_ids = serializers.ListField(
        child=serializers.UUIDField(), allow_empty=False
    )
    source_class = serializers.PrimaryKeyRelatedField(queryset=Classroom.objects.all())
    destination_class = serializers.PrimaryKeyRelatedField(queryset=Classroom.objects.all())
    academic_year = serializers.CharField(max_length=20)
    term = serializers.CharField(max_length=20, required=False, allow_blank=True, allow_null=True)
