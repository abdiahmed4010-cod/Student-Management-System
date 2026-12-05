import datetime
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from rest_framework.test import APIClient

from apps.academics.models import Classroom
from apps.finances.models import MonthlyFeeStructure, StudentInvoice
from apps.finances.services import create_monthly_fee_structure, generate_monthly_fee_invoices, process_payment
from apps.students.models import Student


class MonthlyFeeStructureTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            email="fee-structure-admin@example.test",
            password="Strong!TestPass#2026",
            full_name="Fee Structure Admin",
        )
        self.teacher = get_user_model().objects.create_user(
            email="fee-structure-teacher@example.test",
            password="Strong!TestPass#2026",
            full_name="Fee Structure Teacher",
            role="TEACHER",
        )
        self.class_a = Classroom.objects.create(name="Grade 1", section="A", academic_year="2026-2027")
        self.class_b = Classroom.objects.create(name="Grade 2", section="A", academic_year="2026-2027")
        self.student_a = Student.objects.create(
            admission_number="STD-FEE-001", full_name="Student A", gender="Female",
            date_of_birth=datetime.date(2015, 1, 1), parent_phone="063-0000001",
            classroom=self.class_a, registration_date=datetime.date(2026, 1, 1),
        )
        self.student_b = Student.objects.create(
            admission_number="STD-FEE-002", full_name="Student B", gender="Male",
            date_of_birth=datetime.date(2015, 1, 1), parent_phone="063-0000002",
            classroom=self.class_b, registration_date=datetime.date(2026, 1, 1),
        )

    def create_plan(self, classroom=None, effective_from=datetime.date(2026, 9, 1), monthly_fee="25.00"):
        return create_monthly_fee_structure(
            classroom=classroom or self.class_a,
            academic_year="2026-2027",
            effective_from=effective_from,
            monthly_fee=Decimal(monthly_fee),
            created_by=self.admin,
        )

    def test_create_and_revision_preserve_history_and_calculate_total(self):
        first = self.create_plan(monthly_fee="25.00")
        self.assertEqual(first.monthly_total, Decimal("25.00"))
        second = self.create_plan(effective_from=datetime.date(2026, 10, 1), monthly_fee="30.00")
        first.refresh_from_db()
        self.assertFalse(first.is_active)
        self.assertEqual(first.effective_to, datetime.date(2026, 9, 30))
        self.assertEqual(first.monthly_fee, Decimal("25.00"))
        self.assertEqual(second.monthly_total, Decimal("30.00"))
        self.assertEqual(MonthlyFeeStructure.objects.count(), 2)

    def test_negative_amount_invalid_year_and_duplicate_period_are_rejected(self):
        with self.assertRaises(ValidationError):
            self.create_plan(monthly_fee="-1.00")
        with self.assertRaises(ValidationError):
            self.create_plan(monthly_fee="0.00")
        with self.assertRaises(ValidationError):
            create_monthly_fee_structure(
                classroom=self.class_a, academic_year="2025-2026",
                effective_from=datetime.date(2026, 9, 1), monthly_fee=Decimal("1"),
            )
        self.create_plan()
        with self.assertRaises(ValidationError):
            self.create_plan()

    def test_generation_is_class_specific_idempotent_and_preserves_existing_invoice(self):
        first = self.create_plan(monthly_fee="25.00")
        self.create_plan(classroom=self.class_b, monthly_fee="32.00")
        result = generate_monthly_fee_invoices(month="2026-09")
        self.assertEqual(result["generated"], 2)
        invoice_a = StudentInvoice.objects.get(student=self.student_a, month="2026-09")
        invoice_b = StudentInvoice.objects.get(student=self.student_b, month="2026-09")
        self.assertEqual(invoice_a.total_amount_due, Decimal("25.00"))
        self.assertEqual(invoice_b.total_amount_due, Decimal("32.00"))
        self.assertEqual(invoice_a.items.count(), 1)
        self.assertEqual(invoice_a.items.first().description, "Monthly Fee")
        payment, created = process_payment(
            student=self.student_a, invoice=invoice_a, fee_category="Monthly Fee",
            month="2026-09", amount=Decimal("5.00"), payment_method="Cash",
            user=self.admin, idempotency_key="monthly-fee-test-001",
        )
        self.assertTrue(created)

        revised = self.create_plan(effective_from=datetime.date(2026, 10, 1), monthly_fee="99.00")
        result_again = generate_monthly_fee_invoices(month="2026-09")
        invoice_a.refresh_from_db()
        self.assertEqual(result_again["already_exists"], 2)
        self.assertEqual(invoice_a.total_amount_due, Decimal("25.00"))
        self.assertEqual(invoice_a.total_amount_paid, Decimal("5.00"))
        self.assertEqual(invoice_a.payments.count(), 1)
        payment.refresh_from_db()
        self.assertEqual(payment.amount_paid, Decimal("5.00"))
        self.assertNotEqual(first.id, revised.id)

    def test_missing_configuration_does_not_create_invoice(self):
        result = generate_monthly_fee_invoices(month="2026-09")
        self.assertEqual(result["generated"], 0)
        self.assertEqual(StudentInvoice.objects.count(), 0)
        self.assertEqual(len(result["classes_without_fee_structure"]), 2)

    def test_api_admin_can_create_and_teacher_cannot_manage(self):
        client = APIClient()
        url = reverse("monthly-fee-structure-list")
        payload = {
            "classroom": str(self.class_a.id), "academic_year": "2026-2027",
            "effective_from": "2026-09-01", "monthly_fee": "25.00", "currency": "USD",
        }
        client.force_authenticate(user=self.admin)
        created = client.post(url, payload, format="json")
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.data["monthly_total"], "25.00")
        self.assertEqual(created.data["monthly_fee"], "25.00")

        client.force_authenticate(user=self.teacher)
        denied = client.post(url, {**payload, "effective_from": "2026-10-01"}, format="json")
        self.assertEqual(denied.status_code, 403)
