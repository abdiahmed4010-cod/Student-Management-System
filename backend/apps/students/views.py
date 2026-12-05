"""
Views for Student Registry (Stage 3.8).
"""

import uuid
from django.utils import timezone
from rest_framework import permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from django.db import transaction

from apps.accounts.permissions import HasModulePermission
from apps.accounts.permissions import IsAdminRole
from apps.accounts.rbac import get_scoped_students_queryset
from apps.examinations.models import Examination
from apps.students.models import PromotionHistory, Student
from apps.students.serializers import PromotionRequestSerializer, StudentSerializer


class StudentViewSet(viewsets.ModelViewSet):
    module_name = "students"
    permission_classes = [HasModulePermission]
    serializer_class = StudentSerializer
    queryset = Student.objects.select_related("classroom").all()

    def get_queryset(self):
        user = self.request.user
        qs = get_scoped_students_queryset(user)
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
        search = self.request.query_params.get("search")
        if search:
            qs = qs.filter(full_name__icontains=search)
        gender = self.request.query_params.get("gender")
        if gender:
            qs = qs.filter(gender=gender)
        return qs

    def destroy(self, request, *args, **kwargs):
        instance = self.get_object()

        # Check dependent records to enforce data integrity and prevent cascade/broken relationships
        dependencies = []
        att_count = instance.attendance_records.count()
        if att_count:
            dependencies.append(f"{att_count} attendance record(s)")

        marks_count = instance.exam_marks.count()
        if marks_count:
            dependencies.append(f"{marks_count} examination mark(s)")

        inv_count = instance.invoices.count()
        if inv_count:
            dependencies.append(f"{inv_count} financial invoice(s)")

        pay_count = instance.payments.count()
        if pay_count:
            dependencies.append(f"{pay_count} payment record(s)")

        promo_count = instance.promotions.count()
        if promo_count:
            dependencies.append(f"{promo_count} promotion history record(s)")

        if dependencies:
            dep_summary = ", ".join(dependencies)
            return Response(
                {
                    "detail": (
                        f"Cannot delete student {instance.full_name} ({instance.admission_number}): "
                        f"student has active historical dependencies ({dep_summary}). "
                        f"Academic and financial history must be preserved."
                    ),
                    "dependencies": dependencies,
                    "protected": True,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        try:
            self.perform_destroy(instance)
            return Response(status=status.HTTP_204_NO_CONTENT)
        except Exception as exc:
            return Response(
                {"detail": f"Failed to delete student: {str(exc)}"},
                status=status.HTTP_400_BAD_REQUEST,
            )

    @action(detail=False, methods=["get"], url_path="next-id", permission_classes=[IsAdminRole, HasModulePermission])
    def next_id(self, request):
        year = timezone.localdate().year
        prefix = f"STD-{year}-"
        values = Student.objects.filter(admission_number__startswith=prefix).values_list(
            "admission_number", flat=True
        )
        highest = max(
            (int(value[len(prefix):]) for value in values if value[len(prefix):].isdigit()),
            default=0,
        )
        return Response({"nextId": f"{prefix}{highest + 1:03d}"})

    @action(detail=False, methods=["post"], url_path="promote", permission_classes=[IsAdminRole, HasModulePermission])
    def promote(self, request):
        serializer = PromotionRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        values = serializer.validated_data
        source = values["source_class"]
        destination = values["destination_class"]
        student_ids = list(dict.fromkeys(values["student_ids"]))

        from django.conf import settings as django_settings
        max_batch = getattr(django_settings, "API_MAX_BULK_BATCH_SIZE", 500)
        if len(student_ids) > max_batch:
            return Response(
                {"detail": f"Bulk promotion exceeds maximum batch size of {max_batch} students."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if not Examination.objects.filter(
            classroom=source,
            exam_type="Final",
            academic_year=values["academic_year"],
        ).exists():
            return Response(
                {"detail": "Final Examination has not been registered yet."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        with transaction.atomic():
            students = list(
                Student.objects.select_for_update()
                .filter(id__in=student_ids, classroom=source)
                .order_by("id")
            )
            if len(students) != len(student_ids):
                return Response(
                    {"detail": "One or more selected students are no longer in the source class."},
                    status=status.HTTP_409_CONFLICT,
                )

            history = []
            for student in students:
                history.append(PromotionHistory(
                    student=student,
                    previous_classroom=source,
                    new_classroom=destination,
                    academic_year=values["academic_year"],
                    promoted_date=timezone.localdate(),
                    promoted_by=request.user,
                ))
                student.classroom = destination
                student.save(update_fields=["classroom", "updated_at"])
            PromotionHistory.objects.bulk_create(history)
            updated_students = list(Student.objects.select_related("classroom").filter(id__in=student_ids))

        return Response({
            "success": True,
            "count": len(updated_students),
            "students": StudentSerializer(updated_students, many=True).data,
            "promotions": [{
                "id": str(record.id),
                "student": str(record.student_id),
                "previous_classroom": str(record.previous_classroom_id),
                "new_classroom": str(record.new_classroom_id),
                "academic_year": record.academic_year,
                "promoted_date": record.promoted_date.isoformat(),
                "promoted_by": request.user.full_name,
            } for record in history],
        }, status=status.HTTP_200_OK)

    @action(detail=False, methods=["get"], url_path="promotions", permission_classes=[IsAdminRole, HasModulePermission])
    def promotions(self, request):
        records = PromotionHistory.objects.select_related(
            "student", "previous_classroom", "new_classroom", "promoted_by"
        ).all()
        return Response([{
            "id": str(record.id),
            "student": str(record.student_id),
            "previous_classroom": str(record.previous_classroom_id),
            "new_classroom": str(record.new_classroom_id),
            "academic_year": record.academic_year,
            "promoted_date": record.promoted_date.isoformat(),
            "promoted_by": record.promoted_by.full_name,
        } for record in records])
