"""
DEP-08 Automated Verification Suite:
Dashboard Financial KPI Security (RBAC Matrix) & Financial Calculation Accuracy.

Uses isolated in-memory SQLite fixtures only (no production/staging records).
"""

from datetime import date, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.utils import timezone
from rest_framework import status
from rest_framework.test import APITestCase

from apps.academics.models import AcademicYear, Classroom, Teacher
from apps.accounts.models import UserPermission
from apps.accounts.rbac import provision_user_permissions
from apps.finances.models import (
    Expense,
    FeeStructure,
    Income,
    StudentInvoice,
    StudentPayment,
)
from apps.finances.services import (
    cancel_student_invoice,
    create_monthly_fee_structure,
    generate_student_invoice,
    process_payment,
    refund_payment,
    reverse_payment,
)
from apps.students.models import Student

User = get_user_model()

ALL_FINANCIAL_KEYS = {
    "monthlyFeesCollected",
    "grossPaymentsCollected",
    "totalReversals",
    "totalRefunds",
    "recentTransactions",
    "outstandingFees",
    "totalFeeObligation",
    "feeStatusSummary",
    "partialPaymentsTotal",
    "otherIncome",
    "totalIncome",
    "totalExpenses",
    "netBalance",
}

PAYMENT_KEYS = {
    "monthlyFeesCollected",
    "grossPaymentsCollected",
    "totalReversals",
    "totalRefunds",
    "recentTransactions",
}

FEE_KEYS = {
    "outstandingFees",
    "totalFeeObligation",
    "feeStatusSummary",
}


def _grant_modules(user, modules):
    for mod in modules:
        UserPermission.objects.update_or_create(
            user=user,
            module=mod,
            defaults={"can_view": True, "can_add": True, "can_edit": True},
        )


class DEP08RolePermissionMatrixTests(APITestCase):
    """DEP-08.5 — Full 9-row Role & Permission Test Matrix against Dashboard & Overview APIs."""

    def setUp(self):
        cache.clear()
        self.today = timezone.localdate()
        self.month_str = self.today.strftime("%Y-%m")

        self.superuser = User.objects.create_superuser(
            email="dep08.super@test.com",
            password="StrongPassword123!",
            full_name="DEP08 Superuser",
        )
        self.full_finance_admin = User.objects.create_user(
            email="dep08.fulladmin@test.com",
            password="StrongPassword123!",
            full_name="Full Finance Admin",
            role="ADMIN",
        )
        provision_user_permissions(self.full_finance_admin, "bursar")

        self.teacher_profile = Teacher.objects.create(
            full_name="Ustad Kareem",
            email="dep08.teacher@test.com",
            phone="+252630009901",
            joined_date=date(2025, 9, 1),
        )
        self.teacher_user = User.objects.create_user(
            email=self.teacher_profile.email,
            password="StrongPassword123!",
            full_name=self.teacher_profile.full_name,
            role="TEACHER",
            teacher=self.teacher_profile,
        )
        provision_user_permissions(self.teacher_user, "teacher_default")

        self.inactive_user = User.objects.create_user(
            email="dep08.inactive@test.com",
            password="StrongPassword123!",
            full_name="Inactive Admin",
            role="ADMIN",
            is_active=False,
            status="Deactivated",
        )
        provision_user_permissions(self.inactive_user, "full_admin")

        self.classroom = Classroom.objects.create(
            name="Grade 1",
            section="A",
            capacity=30,
            academic_year="2026-2027",
            teacher=self.teacher_profile,
        )
        self.student = Student.objects.create(
            admission_number="DEP08-001",
            full_name="Amina Yusuf",
            gender="Female",
            date_of_birth=date(2016, 4, 10),
            parent_phone="+252630009902",
            registration_date=date(2026, 1, 10),
            classroom=self.classroom,
        )
        self.fee_structure = FeeStructure.objects.create(
            name="Monthly Tuition",
            code="DEP08-TUIT",
            fee_category="Monthly Fee",
            default_amount=Decimal("100.00"),
            billing_frequency="Monthly",
        )
        self.invoice = generate_student_invoice(
            student=self.student,
            month=self.month_str,
            due_date=self.today,
            fee_items=[
                {
                    "fee_structure": self.fee_structure,
                    "amount": Decimal("100.00"),
                    "description": "Monthly Fee",
                }
            ],
        )
        process_payment(
            student=self.student,
            invoice=self.invoice,
            fee_category="Monthly Fee",
            month=self.month_str,
            amount=Decimal("40.00"),
            payment_method="Cash",
            user=self.full_finance_admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440801",
        )
        Income.objects.create(
            title="Community Waqf",
            category="Donation",
            amount=Decimal("250.00"),
            payment_method="ZAAD",
            date=self.today,
            reference_number="DEP08-INC-01",
            recorded_by=self.full_finance_admin,
        )
        Expense.objects.create(
            title="Electricity Bill",
            category="Utilities",
            amount=Decimal("90.00"),
            payment_method="Cash",
            date=self.today,
            reference_number="DEP08-EXP-01",
            recorded_by=self.full_finance_admin,
        )

    def tearDown(self):
        cache.clear()

    def _make_admin(self, email_prefix, modules):
        user = User.objects.create_user(
            email=f"{email_prefix}@test.com",
            password="StrongPassword123!",
            full_name=email_prefix,
            role="ADMIN",
        )
        _grant_modules(user, modules)
        return user

    def test_1_admin_full_finance_permissions_sees_all_authorized_kpis(self):
        for actor in (self.full_finance_admin, self.superuser):
            self.client.force_authenticate(user=actor)
            res = self.client.get("/api/v1/dashboard/metrics/")
            self.assertEqual(res.status_code, status.HTTP_200_OK)
            data = res.json()
            for key in ALL_FINANCIAL_KEYS:
                self.assertIn(key, data, f"Missing expected key '{key}' for {actor.email}")
            self.assertEqual(data["monthlyFeesCollected"], 40.0)
            self.assertEqual(data["outstandingFees"], 60.0)
            self.assertEqual(data["totalFeeObligation"], 100.0)
            self.assertEqual(data["partialPaymentsTotal"], 40.0)
            self.assertEqual(data["otherIncome"], 250.0)
            self.assertEqual(data["totalIncome"], 290.0)
            self.assertEqual(data["totalExpenses"], 90.0)
            self.assertEqual(data["netBalance"], 200.0)
            self.assertEqual(data["financialPermissions"], {
                "payments": True,
                "fees": True,
                "income": True,
                "expenses": True,
            })

    def test_2_admin_without_payments_can_view_withholds_payment_kpis(self):
        user = self._make_admin("dep08.nopay", ["fees", "income", "expenses"])
        self.client.force_authenticate(user=user)
        res = self.client.get("/api/v1/dashboard/metrics/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()

        for forbidden in PAYMENT_KEYS | {"partialPaymentsTotal", "totalIncome", "netBalance"}:
            self.assertNotIn(forbidden, data, f"Unauthorized payment-derived key '{forbidden}' leaked")
        self.assertEqual(data["outstandingFees"], 60.0)
        self.assertEqual(data["totalFeeObligation"], 100.0)
        self.assertEqual(data["otherIncome"], 250.0)
        self.assertEqual(data["totalExpenses"], 90.0)

        # Alternate overview endpoint must also withhold payments & payment-derived totals
        ov = self.client.get(f"/api/v1/finances/overview/?month={self.month_str}")
        self.assertEqual(ov.status_code, status.HTTP_200_OK)
        ov_data = ov.json()
        for forbidden in ("student_fee_collections", "gross_student_fees", "total_reversals", "total_refunds", "total_income", "net_balance"):
            self.assertNotIn(forbidden, ov_data)
        self.assertEqual(Decimal(ov_data["other_income"]), Decimal("250.00"))
        self.assertEqual(Decimal(ov_data["total_expenses"]), Decimal("90.00"))

    def test_3_admin_without_fees_can_view_withholds_fee_kpis(self):
        user = self._make_admin("dep08.nofees", ["payments", "income", "expenses"])
        self.client.force_authenticate(user=user)
        res = self.client.get("/api/v1/dashboard/metrics/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()

        for forbidden in FEE_KEYS | {"partialPaymentsTotal"}:
            self.assertNotIn(forbidden, data, f"Unauthorized fee key '{forbidden}' leaked")
        self.assertEqual(data["monthlyFeesCollected"], 40.0)
        self.assertEqual(data["otherIncome"], 250.0)
        self.assertEqual(data["totalIncome"], 290.0)
        self.assertEqual(data["totalExpenses"], 90.0)
        self.assertEqual(data["netBalance"], 200.0)

    def test_4_admin_without_income_can_view_withholds_income_kpis(self):
        user = self._make_admin("dep08.noinc", ["payments", "fees", "expenses"])
        self.client.force_authenticate(user=user)
        res = self.client.get("/api/v1/dashboard/metrics/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()

        for forbidden in ("otherIncome", "totalIncome", "netBalance"):
            self.assertNotIn(forbidden, data, f"Unauthorized income key '{forbidden}' leaked")
        self.assertEqual(data["monthlyFeesCollected"], 40.0)
        self.assertEqual(data["outstandingFees"], 60.0)
        self.assertEqual(data["totalExpenses"], 90.0)

        ov = self.client.get(f"/api/v1/finances/overview/?month={self.month_str}")
        self.assertEqual(ov.status_code, status.HTTP_200_OK)
        ov_data = ov.json()
        for forbidden in ("other_income", "total_income", "net_balance"):
            self.assertNotIn(forbidden, ov_data)

    def test_5_admin_without_expenses_can_view_withholds_expense_kpis(self):
        user = self._make_admin("dep08.noexp", ["payments", "fees", "income"])
        self.client.force_authenticate(user=user)
        res = self.client.get("/api/v1/dashboard/metrics/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()

        for forbidden in ("totalExpenses", "netBalance"):
            self.assertNotIn(forbidden, data, f"Unauthorized expense key '{forbidden}' leaked")
        self.assertEqual(data["monthlyFeesCollected"], 40.0)
        self.assertEqual(data["outstandingFees"], 60.0)
        self.assertEqual(data["otherIncome"], 250.0)
        self.assertEqual(data["totalIncome"], 290.0)

        ov = self.client.get(f"/api/v1/finances/overview/?month={self.month_str}")
        self.assertEqual(ov.status_code, status.HTTP_200_OK)
        ov_data = ov.json()
        for forbidden in ("total_expenses", "net_balance"):
            self.assertNotIn(forbidden, ov_data)

    def test_6_admin_with_partial_or_zero_finance_permissions(self):
        # Payments ONLY
        pay_only = self._make_admin("dep08.payonly", ["payments"])
        self.client.force_authenticate(user=pay_only)
        res = self.client.get("/api/v1/dashboard/metrics/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()
        for allowed in PAYMENT_KEYS:
            self.assertIn(allowed, data)
        for forbidden in ALL_FINANCIAL_KEYS - PAYMENT_KEYS:
            self.assertNotIn(forbidden, data)

        # Academic Registrar (zero finance permissions)
        registrar = self._make_admin("dep08.registrar", ["students", "attendance", "examinations"])
        self.client.force_authenticate(user=registrar)
        res_reg = self.client.get("/api/v1/dashboard/metrics/")
        self.assertEqual(res_reg.status_code, status.HTTP_200_OK)
        reg_data = res_reg.json()
        for forbidden in ALL_FINANCIAL_KEYS:
            self.assertNotIn(forbidden, reg_data)
        self.assertIn("totalStudents", reg_data)
        self.assertIn("attendanceToday", reg_data)

        # Zero-finance admin must be denied (403) on /api/v1/finances/overview/
        ov_reg = self.client.get("/api/v1/finances/overview/")
        self.assertEqual(ov_reg.status_code, status.HTTP_403_FORBIDDEN)

    def test_7_teacher_receives_no_financial_kpis(self):
        self.client.force_authenticate(user=self.teacher_user)
        res = self.client.get("/api/v1/dashboard/metrics/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()
        for forbidden in ALL_FINANCIAL_KEYS | {"financialPermissions"}:
            self.assertNotIn(forbidden, data, f"Financial key '{forbidden}' leaked to TEACHER")
        self.assertEqual(data["totalClasses"], 1)
        self.assertEqual(data["totalStudents"], 1)

        # Teacher is blocked from alternate financial overview endpoint
        ov = self.client.get("/api/v1/finances/overview/")
        self.assertEqual(ov.status_code, status.HTTP_403_FORBIDDEN)

    def test_8_inactive_user_rejected(self):
        self.client.force_authenticate(user=self.inactive_user)
        res = self.client.get("/api/v1/dashboard/metrics/")
        self.assertIn(res.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))
        ov = self.client.get("/api/v1/finances/overview/")
        self.assertIn(ov.status_code, (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN))

    def test_9_unauthenticated_user_rejected(self):
        self.client.force_authenticate(user=None)
        res = self.client.get("/api/v1/dashboard/metrics/")
        self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED)
        ov = self.client.get("/api/v1/finances/overview/")
        self.assertEqual(ov.status_code, status.HTTP_401_UNAUTHORIZED)


class DEP08FinancialCalculationTests(APITestCase):
    """DEP-08.1 & DEP-08.6 — All 14 Isolated Financial Calculation & Status Accuracy Cases."""

    def setUp(self):
        cache.clear()
        self.admin = User.objects.create_user(
            email="dep08.calc@test.com",
            password="StrongPassword123!",
            full_name="Calc Bursar",
            role="ADMIN",
        )
        provision_user_permissions(self.admin, "bursar")
        self.client.force_authenticate(user=self.admin)

        self.ay_2025, _ = AcademicYear.objects.get_or_create(
            name="2025-2026",
            defaults={
                "start_date": date(2025, 9, 1),
                "end_date": date(2026, 6, 30),
                "status": "COMPLETED",
                "is_current": False,
            },
        )
        self.ay_2026, _ = AcademicYear.objects.get_or_create(
            name="2026-2027",
            defaults={
                "start_date": date(2026, 9, 1),
                "end_date": date(2027, 6, 30),
                "status": "ACTIVE",
                "is_current": True,
            },
        )

        self.class_a = Classroom.objects.create(
            name="Hifdh A", section="A", capacity=30, academic_year="2026-2027"
        )
        self.class_b = Classroom.objects.create(
            name="Fiqh B", section="B", capacity=30, academic_year="2026-2027"
        )
        self.class_prev = Classroom.objects.create(
            name="Hifdh Prev", section="A", capacity=30, academic_year="2025-2026"
        )

        self.fee_std = FeeStructure.objects.create(
            name="Standard Monthly Fee",
            code="DEP08-STD",
            fee_category="Monthly Fee",
            default_amount=Decimal("100.00"),
        )

    def tearDown(self):
        cache.clear()

    def _create_student(self, adm_no, name, classroom):
        return Student.objects.create(
            admission_number=adm_no,
            full_name=name,
            gender="Male",
            date_of_birth=date(2015, 1, 1),
            parent_phone="+252630001111",
            registration_date=date(2026, 1, 1),
            classroom=classroom,
        )

    def _create_invoice(self, student, month, amount, due_date):
        return generate_student_invoice(
            student=student,
            month=month,
            due_date=due_date,
            fee_items=[
                {
                    "fee_structure": self.fee_std,
                    "amount": Decimal(str(amount)),
                    "description": f"Monthly Fee {month}",
                }
            ],
        )

    def test_01_fully_paid_fee(self):
        s = self._create_student("CALC-01", "Student Paid", self.class_a)
        inv = self._create_invoice(s, "2026-10", "120.00", date(2026, 10, 31))
        process_payment(
            student=s, invoice=inv, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("120.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440901",
        )
        inv.refresh_from_db()
        self.assertEqual(inv.status, StudentInvoice.STATUS_PAID)

        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        self.assertEqual(data["monthlyFeesCollected"], 120.0)
        self.assertEqual(data["totalFeeObligation"], 120.0)
        self.assertEqual(data["outstandingFees"], 0.0)
        self.assertEqual(data["feeStatusSummary"]["paidCount"], 1)
        self.assertEqual(data["feeStatusSummary"]["partiallyPaidCount"], 0)
        self.assertEqual(data["feeStatusSummary"]["unpaidCount"], 0)

    def test_02_partially_paid_fee_included_in_outstanding_and_never_counted_as_paid(self):
        s = self._create_student("CALC-02", "Student Partial", self.class_a)
        inv = self._create_invoice(s, "2026-10", "100.00", date(2026, 10, 31))
        process_payment(
            student=s, invoice=inv, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("35.00"), payment_method="ZAAD", user=self.admin,
            transaction_ref="ZAAD-CALC-02",
        )
        inv.refresh_from_db()
        self.assertEqual(inv.status, StudentInvoice.STATUS_PARTIALLY_PAID)

        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        self.assertEqual(data["monthlyFeesCollected"], 35.0)
        self.assertEqual(data["totalFeeObligation"], 100.0)
        # Previously 0.0 due to "Partial" vs "Partially Paid" bug!
        self.assertEqual(data["outstandingFees"], 65.0)
        self.assertEqual(data["partialPaymentsTotal"], 35.0)
        self.assertEqual(data["feeStatusSummary"]["paidCount"], 0)
        self.assertEqual(data["feeStatusSummary"]["partiallyPaidCount"], 1)
        self.assertEqual(data["feeStatusSummary"]["unpaidCount"], 0)

    def test_03_unpaid_fee_and_overdue_derivation(self):
        s = self._create_student("CALC-03", "Student Unpaid", self.class_a)
        past_due = timezone.localdate() - timedelta(days=5)
        self._create_invoice(s, "2026-10", "90.00", past_due)

        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        self.assertEqual(data["monthlyFeesCollected"], 0.0)
        self.assertEqual(data["totalFeeObligation"], 90.0)
        self.assertEqual(data["outstandingFees"], 90.0)
        self.assertEqual(data["feeStatusSummary"]["paidCount"], 0)
        self.assertEqual(data["feeStatusSummary"]["partiallyPaidCount"], 0)
        self.assertEqual(data["feeStatusSummary"]["unpaidCount"], 1)
        self.assertEqual(data["feeStatusSummary"]["overdueCount"], 1)

    def test_04_multiple_valid_payments_against_one_obligation_no_double_counting(self):
        s = self._create_student("CALC-04", "Student Installments", self.class_a)
        inv = self._create_invoice(s, "2026-10", "100.00", date(2026, 10, 31))
        process_payment(
            student=s, invoice=inv, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("40.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440904",
        )
        process_payment(
            student=s, invoice=inv, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("25.00"), payment_method="eDahab", user=self.admin,
            transaction_ref="EDAHAB-CALC-04B",
        )
        # Replay idempotent first payment — must NOT double count
        process_payment(
            student=s, invoice=inv, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("40.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440904",
        )
        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        self.assertEqual(data["monthlyFeesCollected"], 65.0)
        self.assertEqual(data["outstandingFees"], 35.0)
        self.assertEqual(data["partialPaymentsTotal"], 65.0)
        self.assertEqual(data["feeStatusSummary"]["partiallyPaidCount"], 1)

        # Pay final $35.00 -> Paid
        process_payment(
            student=s, invoice=inv, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("35.00"), payment_method="ZAAD", user=self.admin,
            transaction_ref="ZAAD-CALC-04C",
        )
        data_after = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        self.assertEqual(data_after["monthlyFeesCollected"], 100.0)
        self.assertEqual(data_after["outstandingFees"], 0.0)
        self.assertEqual(data_after["feeStatusSummary"]["paidCount"], 1)
        self.assertEqual(data_after["feeStatusSummary"]["partiallyPaidCount"], 0)

    def test_05_cancelled_invoice_excluded_from_obligations_and_outstanding(self):
        s = self._create_student("CALC-05", "Student Cancelled", self.class_a)
        inv = self._create_invoice(s, "2026-10", "150.00", date(2026, 10, 31))
        cancel_student_invoice(inv, self.admin, reason="Withdrawn before term")

        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        self.assertEqual(data["totalFeeObligation"], 0.0)
        self.assertEqual(data["outstandingFees"], 0.0)
        self.assertEqual(data["feeStatusSummary"]["paidCount"], 0)
        self.assertEqual(data["feeStatusSummary"]["unpaidCount"], 0)
        self.assertEqual(data["feeStatusSummary"]["cancelledCount"], 1)

    def test_06_reversed_and_refunded_payments_reconcile_accurately(self):
        s1 = self._create_student("CALC-06A", "Student Reversed", self.class_a)
        inv1 = self._create_invoice(s1, "2026-10", "80.00", date(2026, 10, 31))
        p1, _ = process_payment(
            student=s1, invoice=inv1, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("80.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440906",
        )
        reverse_payment(
            original_payment=p1, user=self.admin, reason="Posted to wrong student"
        )

        s2 = self._create_student("CALC-06B", "Student Refunded", self.class_a)
        inv2 = self._create_invoice(s2, "2026-10", "100.00", date(2026, 10, 31))
        p2, _ = process_payment(
            student=s2, invoice=inv2, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("100.00"), payment_method="ZAAD", user=self.admin,
            transaction_ref="ZAAD-CALC-06B",
        )
        refund_payment(
            original_payment=p2, amount=Decimal("25.00"), user=self.admin,
            reason="Sibling discount adjustment",
        )

        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        # Gross: 80 + 100 = 180; Reversals: 80; Refunds: 25 => Net collected: 75
        self.assertEqual(data["grossPaymentsCollected"], 180.0)
        self.assertEqual(data["totalReversals"], 80.0)
        self.assertEqual(data["totalRefunds"], 25.0)
        self.assertEqual(data["monthlyFeesCollected"], 75.0)
        # Obligations: 80 + 100 = 180; Outstanding: 80 (Unpaid) + 25 (Partially Paid) = 105
        self.assertEqual(data["totalFeeObligation"], 180.0)
        self.assertEqual(data["outstandingFees"], 105.0)
        self.assertEqual(data["feeStatusSummary"]["unpaidCount"], 1)
        self.assertEqual(data["feeStatusSummary"]["partiallyPaidCount"], 1)
        self.assertEqual(data["feeStatusSummary"]["paidCount"], 0)

    def test_07_multiple_students_mixed_statuses(self):
        s_paid = self._create_student("CALC-07A", "Paid Student", self.class_a)
        s_part = self._create_student("CALC-07B", "Partial Student", self.class_a)
        s_unpd = self._create_student("CALC-07C", "Unpaid Student", self.class_a)

        inv_paid = self._create_invoice(s_paid, "2026-10", "100.00", date(2026, 10, 31))
        inv_part = self._create_invoice(s_part, "2026-10", "80.00", date(2026, 10, 31))
        self._create_invoice(s_unpd, "2026-10", "60.00", date(2026, 10, 31))

        process_payment(
            student=s_paid, invoice=inv_paid, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("100.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440907",
        )
        process_payment(
            student=s_part, invoice=inv_part, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("30.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440908",
        )

        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        self.assertEqual(data["totalFeeObligation"], 240.0)
        self.assertEqual(data["monthlyFeesCollected"], 130.0)
        self.assertEqual(data["outstandingFees"], 110.0)  # 50 + 60
        self.assertEqual(data["partialPaymentsTotal"], 30.0)
        self.assertEqual(data["feeStatusSummary"]["paidCount"], 1)
        self.assertEqual(data["feeStatusSummary"]["partiallyPaidCount"], 1)
        self.assertEqual(data["feeStatusSummary"]["unpaidCount"], 1)

    def test_08_different_classrooms_and_class_specific_monthly_fee_structures(self):
        plan_a = create_monthly_fee_structure(
            classroom=self.class_a, academic_year="2026-2027",
            effective_from=date(2026, 9, 1), monthly_fee=Decimal("55.00"), created_by=self.admin,
        )
        plan_b = create_monthly_fee_structure(
            classroom=self.class_b, academic_year="2026-2027",
            effective_from=date(2026, 9, 1), monthly_fee=Decimal("95.00"), created_by=self.admin,
        )
        sa = self._create_student("CALC-08A", "Class A Student", self.class_a)
        sb = self._create_student("CALC-08B", "Class B Student", self.class_b)

        inv_a = generate_student_invoice(
            student=sa, month="2026-10", due_date=date(2026, 10, 31),
            fee_items=[{"fee_structure": plan_a.monthly_fee_structure, "amount": plan_a.monthly_fee, "description": "Monthly Fee"}],
        )
        inv_b = generate_student_invoice(
            student=sb, month="2026-10", due_date=date(2026, 10, 31),
            fee_items=[{"fee_structure": plan_b.monthly_fee_structure, "amount": plan_b.monthly_fee, "description": "Monthly Fee"}],
        )
        process_payment(
            student=sa, invoice=inv_a, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("20.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440909",
        )
        process_payment(
            student=sb, invoice=inv_b, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("95.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440910",
        )

        # Class A isolated
        data_a = self.client.get(f"/api/v1/dashboard/metrics/?month=2026-10&class_id={self.class_a.id}").json()
        self.assertEqual(data_a["totalFeeObligation"], 55.0)
        self.assertEqual(data_a["monthlyFeesCollected"], 20.0)
        self.assertEqual(data_a["outstandingFees"], 35.0)

        # Class B isolated
        data_b = self.client.get(f"/api/v1/dashboard/metrics/?month=2026-10&class_id={self.class_b.id}").json()
        self.assertEqual(data_b["totalFeeObligation"], 95.0)
        self.assertEqual(data_b["monthlyFeesCollected"], 95.0)
        self.assertEqual(data_b["outstandingFees"], 0.0)

    def test_09_different_academic_years_isolated(self):
        s_prev = self._create_student("CALC-09A", "Prev Year Student", self.class_prev)
        s_curr = self._create_student("CALC-09B", "Curr Year Student", self.class_a)

        inv_prev = self._create_invoice(s_prev, "2025-10", "70.00", date(2025, 10, 31))
        inv_curr = self._create_invoice(s_curr, "2026-10", "110.00", date(2026, 10, 31))

        process_payment(
            student=s_prev, invoice=inv_prev, fee_category="Monthly Fee", month="2025-10",
            amount=Decimal("50.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440911",
        )
        process_payment(
            student=s_curr, invoice=inv_curr, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("40.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440912",
        )
        Income.objects.create(
            title="Prev Year Grant", category="Grant", amount=Decimal("500.00"),
            payment_method="Cash", date=date(2025, 11, 15), reference_number="INC-AY-25",
            recorded_by=self.admin,
        )
        Income.objects.create(
            title="Curr Year Grant", category="Grant", amount=Decimal("300.00"),
            payment_method="Cash", date=date(2026, 11, 15), reference_number="INC-AY-26",
            recorded_by=self.admin,
        )

        data_2025 = self.client.get("/api/v1/dashboard/metrics/?academic_year=2025-2026").json()
        self.assertEqual(data_2025["totalFeeObligation"], 70.0)
        self.assertEqual(data_2025["monthlyFeesCollected"], 50.0)
        self.assertEqual(data_2025["outstandingFees"], 20.0)
        self.assertEqual(data_2025["otherIncome"], 500.0)
        self.assertEqual(data_2025["totalIncome"], 550.0)

        data_2026 = self.client.get("/api/v1/dashboard/metrics/?academic_year=2026-2027").json()
        self.assertEqual(data_2026["totalFeeObligation"], 110.0)
        self.assertEqual(data_2026["monthlyFeesCollected"], 40.0)
        self.assertEqual(data_2026["outstandingFees"], 70.0)
        self.assertEqual(data_2026["otherIncome"], 300.0)
        self.assertEqual(data_2026["totalIncome"], 340.0)

    def test_10_and_11_income_and_expense_records_not_mixed_with_student_payments(self):
        s = self._create_student("CALC-10", "Fee Student", self.class_a)
        inv = self._create_invoice(s, "2026-10", "100.00", date(2026, 10, 31))
        process_payment(
            student=s, invoice=inv, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("60.00"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440913",
        )
        Income.objects.create(
            title="Bookshop", category="Bookshop", amount=Decimal("140.00"),
            payment_method="Cash", date=date(2026, 10, 10), reference_number="INC-10",
            recorded_by=self.admin,
        )
        Expense.objects.create(
            title="Water Bill", category="Utilities", amount=Decimal("75.00"),
            payment_method="ZAAD", date=date(2026, 10, 12), reference_number="EXP-10",
            recorded_by=self.admin,
        )

        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        self.assertEqual(data["monthlyFeesCollected"], 60.0)
        self.assertEqual(data["otherIncome"], 140.0)
        self.assertEqual(data["totalIncome"], 200.0)
        self.assertEqual(data["totalExpenses"], 75.0)
        self.assertEqual(data["netBalance"], 125.0)

    def test_12_empty_financial_dataset_returns_safe_zeros(self):
        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        self.assertEqual(data["monthlyFeesCollected"], 0.0)
        self.assertEqual(data["grossPaymentsCollected"], 0.0)
        self.assertEqual(data["totalReversals"], 0.0)
        self.assertEqual(data["totalRefunds"], 0.0)
        self.assertEqual(data["outstandingFees"], 0.0)
        self.assertEqual(data["totalFeeObligation"], 0.0)
        self.assertEqual(data["partialPaymentsTotal"], 0.0)
        self.assertEqual(data["otherIncome"], 0.0)
        self.assertEqual(data["totalIncome"], 0.0)
        self.assertEqual(data["totalExpenses"], 0.0)
        self.assertEqual(data["netBalance"], 0.0)
        self.assertEqual(data["recentTransactions"], [])
        self.assertEqual(data["feeStatusSummary"], {
            "paidCount": 0,
            "partiallyPaidCount": 0,
            "unpaidCount": 0,
            "overdueCount": 0,
            "cancelledCount": 0,
        })

    def test_13_decimal_precision_with_fractional_currency_units(self):
        s1 = self._create_student("CALC-13A", "Frac One", self.class_a)
        s2 = self._create_student("CALC-13B", "Frac Two", self.class_a)
        inv1 = self._create_invoice(s1, "2026-10", "33.33", date(2026, 10, 31))
        inv2 = self._create_invoice(s2, "2026-10", "19.99", date(2026, 10, 31))

        # Classic IEEE-754 floating-point trap values: 0.10 + 0.20 and 12.75 + 7.01
        process_payment(
            student=s1, invoice=inv1, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("0.10"), payment_method="Cash", user=self.admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440914",
        )
        process_payment(
            student=s1, invoice=inv1, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("0.20"), payment_method="ZAAD", user=self.admin,
            transaction_ref="ZAAD-FRAC-13B",
        )
        process_payment(
            student=s2, invoice=inv2, fee_category="Monthly Fee", month="2026-10",
            amount=Decimal("12.75"), payment_method="eDahab", user=self.admin,
            transaction_ref="EDAHAB-FRAC-13C",
        )
        Income.objects.create(
            title="Fractional Income", category="Other", amount=Decimal("14.37"),
            payment_method="Cash", date=date(2026, 10, 15), reference_number="INC-FRAC-1",
            recorded_by=self.admin,
        )
        Expense.objects.create(
            title="Fractional Expense", category="Other", amount=Decimal("7.01"),
            payment_method="Cash", date=date(2026, 10, 16), reference_number="EXP-FRAC-1",
            recorded_by=self.admin,
        )

        data = self.client.get("/api/v1/dashboard/metrics/?month=2026-10").json()
        # Independent exact Decimal calculations:
        # Obligations: 33.33 + 19.99 = 53.32
        # Collected: 0.10 + 0.20 + 12.75 = 13.05
        # Outstanding: (33.33 - 0.30) + (19.99 - 12.75) = 33.03 + 7.24 = 40.27
        # Other Income: 14.37 -> Total Income: 27.42
        # Expenses: 7.01 -> Net Balance: 20.41
        self.assertEqual(data["totalFeeObligation"], 53.32)
        self.assertEqual(data["monthlyFeesCollected"], 13.05)
        self.assertEqual(data["outstandingFees"], 40.27)
        self.assertEqual(data["partialPaymentsTotal"], 13.05)
        self.assertEqual(data["otherIncome"], 14.37)
        self.assertEqual(data["totalIncome"], 27.42)
        self.assertEqual(data["totalExpenses"], 7.01)
        self.assertEqual(data["netBalance"], 20.41)

    def test_14_date_filter_boundaries_and_validation(self):
        s = self._create_student("CALC-14", "Date Boundary Student", self.class_a)
        inv_before = self._create_invoice(s, "2026-09", "50.00", date(2026, 9, 30))
        inv_inside = self._create_invoice(s, "2026-10", "100.00", date(2026, 10, 15))
        inv_after = self._create_invoice(s, "2026-11", "75.00", date(2026, 11, 1))

        # Create payments on exact boundary dates
        StudentPayment.objects.create(
            receipt_number="REC-BND-1", invoice=inv_before, student=s,
            fee_category="Monthly Fee", month="2026-09", amount_due=Decimal("50.00"),
            amount_paid=Decimal("50.00"), payment_method="Cash",
            payment_date=date(2026, 9, 30), transaction_ref="BND-REF-1",
            recorded_by=self.admin, transaction_type="Payment",
        )
        inv_before.total_amount_paid = Decimal("50.00")
        inv_before.reconcile_status()
        inv_before.save()

        StudentPayment.objects.create(
            receipt_number="REC-BND-2", invoice=inv_inside, student=s,
            fee_category="Monthly Fee", month="2026-10", amount_due=Decimal("100.00"),
            amount_paid=Decimal("40.00"), payment_method="Cash",
            payment_date=date(2026, 10, 1), transaction_ref="BND-REF-2",
            recorded_by=self.admin, transaction_type="Payment",
        )
        StudentPayment.objects.create(
            receipt_number="REC-BND-3", invoice=inv_inside, student=s,
            fee_category="Monthly Fee", month="2026-10", amount_due=Decimal("100.00"),
            amount_paid=Decimal("20.00"), payment_method="Cash",
            payment_date=date(2026, 10, 31), transaction_ref="BND-REF-3",
            recorded_by=self.admin, transaction_type="Payment",
        )
        inv_inside.total_amount_paid = Decimal("60.00")
        inv_inside.reconcile_status()
        inv_inside.save()

        StudentPayment.objects.create(
            receipt_number="REC-BND-4", invoice=inv_after, student=s,
            fee_category="Monthly Fee", month="2026-11", amount_due=Decimal("75.00"),
            amount_paid=Decimal("75.00"), payment_method="Cash",
            payment_date=date(2026, 11, 1), transaction_ref="BND-REF-4",
            recorded_by=self.admin, transaction_type="Payment",
        )
        inv_after.total_amount_paid = Decimal("75.00")
        inv_after.reconcile_status()
        inv_after.save()

        # Boundary incomes & expenses
        Income.objects.create(title="Before", category="Misc", amount=Decimal("10.00"), payment_method="Cash", date=date(2026, 9, 30), reference_number="IB1", recorded_by=self.admin)
        Income.objects.create(title="Start", category="Misc", amount=Decimal("25.00"), payment_method="Cash", date=date(2026, 10, 1), reference_number="IB2", recorded_by=self.admin)
        Income.objects.create(title="End", category="Misc", amount=Decimal("35.00"), payment_method="Cash", date=date(2026, 10, 31), reference_number="IB3", recorded_by=self.admin)
        Income.objects.create(title="After", category="Misc", amount=Decimal("99.00"), payment_method="Cash", date=date(2026, 11, 1), reference_number="IB4", recorded_by=self.admin)

        Expense.objects.create(title="Before", category="Misc", amount=Decimal("15.00"), payment_method="Cash", date=date(2026, 9, 30), reference_number="EB1", recorded_by=self.admin)
        Expense.objects.create(title="Inside", category="Misc", amount=Decimal("20.00"), payment_method="Cash", date=date(2026, 10, 31), reference_number="EB2", recorded_by=self.admin)
        Expense.objects.create(title="After", category="Misc", amount=Decimal("88.00"), payment_method="Cash", date=date(2026, 11, 1), reference_number="EB3", recorded_by=self.admin)

        # Inclusive [2026-10-01, 2026-10-31]
        data = self.client.get(
            "/api/v1/dashboard/metrics/?start_date=2026-10-01&end_date=2026-10-31"
        ).json()
        self.assertEqual(data["monthlyFeesCollected"], 60.0)
        self.assertEqual(data["totalFeeObligation"], 100.0)
        self.assertEqual(data["outstandingFees"], 40.0)
        self.assertEqual(data["otherIncome"], 60.0)  # 25 + 35
        self.assertEqual(data["totalIncome"], 120.0)
        self.assertEqual(data["totalExpenses"], 20.0)
        self.assertEqual(data["netBalance"], 100.0)

        # Invalid date filters -> 400 Bad Request
        bad_range = self.client.get(
            "/api/v1/dashboard/metrics/?start_date=2026-11-01&end_date=2026-10-01"
        )
        self.assertEqual(bad_range.status_code, status.HTTP_400_BAD_REQUEST)

        bad_month = self.client.get("/api/v1/dashboard/metrics/?month=2026-13")
        self.assertEqual(bad_month.status_code, status.HTTP_400_BAD_REQUEST)

        bad_date = self.client.get("/api/v1/dashboard/metrics/?start_date=not-a-date")
        self.assertEqual(bad_date.status_code, status.HTTP_400_BAD_REQUEST)
