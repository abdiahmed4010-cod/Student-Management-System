"""
Views for SystemSetting singleton (Stage 3.8) and Dashboard Metrics (Stage 3.9 / DEP-08).
"""

from decimal import Decimal
import uuid

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.academics.models import Classroom, Teacher
from apps.accounts.permissions import HasModulePermission, IsAuthenticatedActiveUser
from apps.accounts.rbac import (
    check_permission,
    get_active_teacher_profile,
    get_scoped_classrooms_queryset,
    get_scoped_subjects_queryset,
)
from apps.attendance.models import AttendanceRecord
from apps.core.models import SystemSetting
from apps.core.serializers import SystemSettingSerializer
from apps.finances.models import StudentInvoice, StudentPayment
from apps.finances.services import (
    get_dashboard_fee_summary,
    get_financial_overview,
    parse_iso_date,
    parse_month_bounds,
    quantize_money,
)
from apps.students.models import Student


def _decimal_to_amount(value: Decimal) -> float:
    """Convert a quantized Decimal monetary total for JSON serialization."""
    return float(quantize_money(value))


class SystemSettingView(APIView):
    """
    GET: Returns the singleton institution system settings.
    PUT/PATCH: Updates institution system settings (Admin only).
    """

    module_name = "settings"
    permission_classes = [HasModulePermission]

    def get_object(self):
        obj, _ = SystemSetting.objects.get_or_create(id=1)
        return obj

    def get(self, request):
        obj = self.get_object()
        serializer = SystemSettingSerializer(obj)
        return Response(serializer.data)

    def put(self, request):
        obj = self.get_object()
        serializer = SystemSettingSerializer(obj, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return Response(serializer.data)

    def patch(self, request):
        return self.put(request)


class DashboardMetricsView(APIView):
    """
    Returns aggregated dashboard metrics (Stage 3.9 / DEP-08).
    - Active ADMIN users receive institutional non-financial KPIs plus ONLY the
      financial KPIs authorized by their granular module permissions
      (`payments.can_view`, `fees.can_view`, `income.can_view`, `expenses.can_view`).
      Unauthorized financial fields are withheld from the serialized response.
    - Active TEACHER users receive strictly scoped academic KPIs (assigned students,
      assigned classes, assigned subjects, attendance) with zero financial fields.
    """

    permission_classes = [IsAuthenticatedActiveUser]

    def get(self, request):
        user = request.user
        role = getattr(user, "role", None)
        if role not in {"ADMIN", "TEACHER"}:
            return Response(
                {"detail": "Account role is invalid or incomplete."},
                status=status.HTTP_403_FORBIDDEN,
            )
        is_admin = role == "ADMIN"
        today = timezone.localdate()

        if is_admin:
            month_param = (request.query_params.get("month") or "").strip() or None
            start_date_param = (request.query_params.get("start_date") or "").strip() or None
            end_date_param = (request.query_params.get("end_date") or "").strip() or None
            academic_year_param = (request.query_params.get("academic_year") or "").strip() or None
            class_id_param = (request.query_params.get("class_id") or "").strip() or None

            try:
                if month_param:
                    parse_month_bounds(month_param)
                parsed_start = parse_iso_date(start_date_param, "start_date") if start_date_param else None
                parsed_end = parse_iso_date(end_date_param, "end_date") if end_date_param else None
                if parsed_start and parsed_end and parsed_start > parsed_end:
                    raise DjangoValidationError("start_date cannot be after end_date.")
                if class_id_param:
                    uuid.UUID(class_id_param)
            except (DjangoValidationError, ValueError) as exc:
                msg = exc.message if hasattr(exc, "message") else (
                    exc.messages if hasattr(exc, "messages") else str(exc)
                )
                return Response({"detail": msg}, status=status.HTTP_400_BAD_REQUEST)

            total_students = Student.objects.count()
            total_teachers = Teacher.objects.count()
            total_classes = Classroom.objects.count()

            today_att = AttendanceRecord.objects.filter(date=today)
            present = today_att.filter(status="Present").count()
            absent = today_att.filter(status="Absent").count()
            excused = today_att.filter(status="Excused").count()
            total_att = today_att.count()
            attendance_percentage = round((present / total_att) * 100) if total_att > 0 else 0

            class_distribution = [
                {
                    "classId": str(cls.id),
                    "className": cls.name,
                    "studentCount": cls.students.count(),
                }
                for cls in Classroom.objects.all()
            ]

            recent_students = [
                {
                    "id": str(student.id),
                    "fullName": student.full_name,
                    "classId": str(student.classroom_id) if student.classroom_id else "",
                    "registrationDate": str(student.registration_date),
                }
                for student in Student.objects.select_related("classroom").order_by("-created_at")[:5]
            ]

            can_view_payments = check_permission(user, "payments", "can_view")
            can_view_fees = check_permission(user, "fees", "can_view")
            can_view_income = check_permission(user, "income", "can_view")
            can_view_expenses = check_permission(user, "expenses", "can_view")

            payload = {
                "totalStudents": total_students,
                "totalTeachers": total_teachers,
                "totalClasses": total_classes,
                "attendancePercentage": attendance_percentage,
                "attendanceToday": {
                    "present": present,
                    "absent": absent,
                    "excused": excused,
                    "total": total_att,
                },
                "classDistribution": class_distribution,
                "recentStudents": recent_students,
                "financialPermissions": {
                    "payments": can_view_payments,
                    "fees": can_view_fees,
                    "income": can_view_income,
                    "expenses": can_view_expenses,
                },
            }

            has_explicit_scope = bool(
                month_param or start_date_param or end_date_param or academic_year_param
            )
            overview_month = month_param if month_param else (
                None if has_explicit_scope else today.strftime("%Y-%m")
            )

            overview = None
            if can_view_payments or can_view_income or can_view_expenses:
                overview = get_financial_overview(
                    month=overview_month,
                    start_date=parsed_start,
                    end_date=parsed_end,
                    academic_year=academic_year_param,
                    class_id=class_id_param,
                )

            fee_summary = None
            if can_view_fees:
                fee_summary = get_dashboard_fee_summary(
                    month=month_param,
                    start_date=parsed_start,
                    end_date=parsed_end,
                    academic_year=academic_year_param,
                    class_id=class_id_param,
                    as_of_date=today,
                )

            if can_view_payments and overview is not None:
                payload["monthlyFeesCollected"] = _decimal_to_amount(overview["student_fee_collections"])
                payload["grossPaymentsCollected"] = _decimal_to_amount(overview["gross_student_fees"])
                payload["totalReversals"] = _decimal_to_amount(overview["total_reversals"])
                payload["totalRefunds"] = _decimal_to_amount(overview["total_refunds"])

                tx_qs = (
                    StudentPayment.objects.select_related("student", "student__classroom")
                    .filter(transaction_type=StudentPayment.TX_PAYMENT)
                    .exclude(invoice__status=StudentInvoice.STATUS_CANCELLED)
                )
                if academic_year_param:
                    tx_qs = tx_qs.filter(student__classroom__academic_year=academic_year_param)
                if class_id_param:
                    tx_qs = tx_qs.filter(student__classroom_id=class_id_param)
                if month_param:
                    tx_qs = tx_qs.filter(month=month_param)
                else:
                    if parsed_start:
                        tx_qs = tx_qs.filter(payment_date__gte=parsed_start)
                    if parsed_end:
                        tx_qs = tx_qs.filter(payment_date__lte=parsed_end)

                payload["recentTransactions"] = [
                    {
                        "id": str(payment.id),
                        "studentId": str(payment.student_id),
                        "feeCategory": payment.fee_category,
                        "paymentMethod": payment.payment_method,
                        "amountPaid": _decimal_to_amount(payment.amount_paid),
                        "paymentDate": str(payment.payment_date),
                    }
                    for payment in tx_qs.order_by("-payment_date", "-created_at")[:5]
                ]

            if can_view_fees and fee_summary is not None:
                payload["outstandingFees"] = _decimal_to_amount(fee_summary["outstanding_fees"])
                payload["totalFeeObligation"] = _decimal_to_amount(fee_summary["total_fee_obligation"])
                payload["feeStatusSummary"] = {
                    "paidCount": fee_summary["paid_count"],
                    "partiallyPaidCount": fee_summary["partially_paid_count"],
                    "unpaidCount": fee_summary["unpaid_count"],
                    "overdueCount": fee_summary["overdue_count"],
                    "cancelledCount": fee_summary["cancelled_count"],
                }

            if can_view_fees and can_view_payments and fee_summary is not None:
                payload["partialPaymentsTotal"] = _decimal_to_amount(fee_summary["partial_payments_total"])

            if can_view_income and overview is not None:
                payload["otherIncome"] = _decimal_to_amount(overview["other_income"])

            if can_view_payments and can_view_income and overview is not None:
                payload["totalIncome"] = _decimal_to_amount(overview["total_income"])

            if can_view_expenses and overview is not None:
                payload["totalExpenses"] = _decimal_to_amount(overview["total_expenses"])

            if can_view_payments and can_view_income and can_view_expenses and overview is not None:
                payload["netBalance"] = _decimal_to_amount(overview["net_balance"])

            return Response(payload)

        # Teacher scoped metrics — zero financial keys or values
        teacher = get_active_teacher_profile(user)
        if teacher:
            classes_qs = get_scoped_classrooms_queryset(user)
            subjects_qs = get_scoped_subjects_queryset(user)

            academic_year_param = (request.query_params.get("academic_year") or "").strip() or None
            class_id_param = (request.query_params.get("class_id") or "").strip() or None
            if academic_year_param:
                classes_qs = classes_qs.filter(academic_year=academic_year_param)
                subjects_qs = subjects_qs.filter(classroom__academic_year=academic_year_param)
            if class_id_param:
                try:
                    uuid.UUID(class_id_param)
                except ValueError:
                    return Response({"detail": "Invalid class_id parameter."}, status=status.HTTP_400_BAD_REQUEST)
                classes_qs = classes_qs.filter(id=class_id_param)
                subjects_qs = subjects_qs.filter(classroom_id=class_id_param)

            assigned_class_ids = list(classes_qs.values_list("id", flat=True))
            total_classes = len(assigned_class_ids)
            students_qs = Student.objects.filter(classroom_id__in=assigned_class_ids)
            total_students = students_qs.count()
            total_subjects = subjects_qs.count()

            today_att = AttendanceRecord.objects.filter(classroom_id__in=assigned_class_ids, date=today)
            present = today_att.filter(status="Present").count()
            absent = today_att.filter(status="Absent").count()
            excused = today_att.filter(status="Excused").count()
            total_att = today_att.count()
            attendance_percentage = round((present / total_att) * 100) if total_att > 0 else 0

            class_distribution = [
                {
                    "classId": str(cls.id),
                    "className": cls.name,
                    "studentCount": cls.students.count(),
                }
                for cls in classes_qs
            ]
            total_teachers = 1
        else:
            total_classes = 0
            total_students = 0
            total_subjects = 0
            total_teachers = 0
            attendance_percentage = 0
            present = absent = excused = total_att = 0
            class_distribution = []

        return Response({
            "totalStudents": total_students,
            "totalTeachers": total_teachers,
            "totalClasses": total_classes,
            "totalSubjects": total_subjects,
            "attendancePercentage": attendance_percentage,
            "attendanceToday": {
                "present": present,
                "absent": absent,
                "excused": excused,
                "total": total_att,
            },
            "classDistribution": class_distribution,
        })

