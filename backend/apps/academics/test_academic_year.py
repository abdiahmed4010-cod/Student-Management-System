import datetime
import threading
import uuid
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection, transaction
from django.db.models import ProtectedError
from django.test import TestCase, TransactionTestCase
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import User
from apps.accounts.rbac import provision_user_permissions
from apps.academics.models import AcademicYear, Classroom, Subject
from apps.core.models import SystemSetting
from apps.examinations.models import Examination
from apps.finances.models import FeeStructure, MonthlyFeeStructure
from apps.students.models import PromotionHistory, Student


class AcademicYearModelTests(TestCase):
    def test_create_and_dates_validation(self):
        # Invalid: end_date <= start_date
        ay = AcademicYear(
            name="2030-2031",
            start_date=datetime.date(2030, 9, 1),
            end_date=datetime.date(2030, 8, 1),
        )
        with self.assertRaises(ValidationError):
            ay.clean()

        with self.assertRaises(ValidationError):
            ay.save()

    def test_overlap_validation_on_save(self):
        AcademicYear.objects.create(
            name="2028-2029",
            start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2029, 6, 30),
            status="PLANNED",
        )
        # Overlapping year via objects.create must raise ValidationError on save()
        with self.assertRaises(ValidationError):
            AcademicYear.objects.create(
                name="2028-Mid",
                start_date=datetime.date(2029, 1, 1),
                end_date=datetime.date(2029, 12, 31),
                status="PLANNED",
            )

    def test_is_current_slot_synchronization(self):
        y1 = AcademicYear.objects.create(
            name="2031-2032",
            start_date=datetime.date(2031, 9, 1),
            end_date=datetime.date(2032, 6, 30),
            status="ACTIVE",
            is_current=True,
        )
        self.assertTrue(y1.is_current)
        self.assertTrue(y1.is_current_slot)

        y2 = AcademicYear.objects.create(
            name="2032-2033",
            start_date=datetime.date(2032, 9, 1),
            end_date=datetime.date(2033, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        self.assertFalse(y2.is_current)
        self.assertIsNone(y2.is_current_slot)

        # Switch y2 to current
        y2.is_current = True
        y2.save()

        y1.refresh_from_db()
        y2.refresh_from_db()

        self.assertFalse(y1.is_current)
        self.assertIsNone(y1.is_current_slot)
        self.assertTrue(y2.is_current)
        self.assertTrue(y2.is_current_slot)

    def test_database_enforces_single_current_slot_uniqueness(self):
        y1 = AcademicYear.objects.create(
            name="2034-2035",
            start_date=datetime.date(2034, 9, 1),
            end_date=datetime.date(2035, 6, 30),
            status="ACTIVE",
            is_current=True,
        )
        y2 = AcademicYear.objects.create(
            name="2035-2036",
            start_date=datetime.date(2035, 9, 1),
            end_date=datetime.date(2036, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE studently_academic_years SET is_current = 1 WHERE id = %s",
                        [y2.pk.hex],
                    )
        y1.refresh_from_db()
        y2.refresh_from_db()
        self.assertTrue(y1.is_current)
        self.assertFalse(y2.is_current)

    def test_model_protected_deletion_current_year(self):
        ay = AcademicYear.objects.create(
            name="2036-2037",
            start_date=datetime.date(2036, 9, 1),
            end_date=datetime.date(2037, 6, 30),
            status="ACTIVE",
            is_current=True,
        )
        with self.assertRaises(ProtectedError):
            ay.delete()

    def test_direct_orm_activation_uses_serialized_transition(self):
        current = AcademicYear.objects.create(
            name="2043-2044",
            start_date=datetime.date(2043, 9, 1),
            end_date=datetime.date(2044, 6, 30),
            status="ACTIVE",
            is_current=True,
        )
        next_year = AcademicYear.objects.create(
            name="2044-2045",
            start_date=datetime.date(2044, 9, 1),
            end_date=datetime.date(2045, 6, 30),
            status="PLANNED",
        )
        AcademicYear.objects.filter(pk=next_year.pk).update(is_current=True)
        current.refresh_from_db()
        next_year.refresh_from_db()
        self.assertFalse(current.is_current)
        self.assertEqual(current.status, "COMPLETED")
        self.assertTrue(next_year.is_current)
        self.assertTrue(next_year.is_current_slot)
        self.assertEqual(AcademicYear.objects.filter(is_current=True).count(), 1)

    def test_orm_date_update_rejects_overlap(self):
        first = AcademicYear.objects.create(
            name="2046-2047",
            start_date=datetime.date(2046, 9, 1),
            end_date=datetime.date(2047, 6, 30),
            status="PLANNED",
        )
        second = AcademicYear.objects.create(
            name="2047-2048",
            start_date=datetime.date(2047, 9, 1),
            end_date=datetime.date(2048, 6, 30),
            status="PLANNED",
        )
        with self.assertRaises(ValidationError):
            AcademicYear.objects.filter(pk=second.pk).update(
                start_date=datetime.date(2047, 1, 1)
            )
        second.refresh_from_db()
        self.assertEqual(second.start_date, datetime.date(2047, 9, 1))

    def test_model_protected_deletion_classes(self):
        ay = AcademicYear.objects.create(
            name="2037-2038",
            start_date=datetime.date(2037, 9, 1),
            end_date=datetime.date(2038, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        Classroom.objects.create(name="Grade 1", section="A", academic_year=ay.name)
        with self.assertRaises(ProtectedError):
            ay.delete()

    def test_model_protected_deletion_examinations(self):
        ay = AcademicYear.objects.create(
            name="2038-2039",
            start_date=datetime.date(2038, 9, 1),
            end_date=datetime.date(2039, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        cls = Classroom.objects.create(name="Grade 2", section="A", academic_year="2020-2021")
        sub = Subject.objects.create(classroom=cls, name="Math")
        Examination.objects.create(
            classroom=cls,
            subject=sub,
            exam_type="Midterm",
            academic_year=ay.name,
            recorded_date=datetime.date(2038, 10, 1),
        )
        with self.assertRaises(ProtectedError):
            ay.delete()

    def test_model_protected_deletion_fee_structures(self):
        ay = AcademicYear.objects.create(
            name="2039-2040",
            start_date=datetime.date(2039, 9, 1),
            end_date=datetime.date(2040, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        cls = Classroom.objects.create(name="Grade 3", section="A", academic_year="2020-2021")
        MonthlyFeeStructure.objects.create(
            classroom=cls,
            academic_year=ay.name,
            effective_from=datetime.date(2039, 9, 1),
        )
        with self.assertRaises(ProtectedError):
            ay.delete()

    def test_model_protected_deletion_promotions(self):
        ay = AcademicYear.objects.create(
            name="2040-2041",
            start_date=datetime.date(2040, 9, 1),
            end_date=datetime.date(2041, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        c1 = Classroom.objects.create(name="Grade 4", section="A", academic_year="2020-2021")
        c2 = Classroom.objects.create(name="Grade 5", section="A", academic_year="2020-2021")
        user = User.objects.create_user(email="prom@test.com", password="Password123!", role="ADMIN", full_name="Admin")
        student = Student.objects.create(
            admission_number="STD-2040-001",
            full_name="Promo Student",
            gender="Male",
            date_of_birth=datetime.date(2012, 1, 1),
            parent_phone="063000000",
            classroom=c1,
            registration_date=datetime.date(2040, 1, 1),
        )
        PromotionHistory.objects.create(
            student=student,
            previous_classroom=c1,
            new_classroom=c2,
            academic_year=ay.name,
            promoted_date=datetime.date(2040, 9, 1),
            promoted_by=user,
        )
        with self.assertRaises(ProtectedError):
            ay.delete()

    def test_model_protected_deletion_system_setting(self):
        ay = AcademicYear.objects.create(
            name="2041-2042",
            start_date=datetime.date(2041, 9, 1),
            end_date=datetime.date(2042, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        setting = SystemSetting.load()
        setting.academic_year = ay.name
        setting.save(update_fields=["academic_year"])
        with self.assertRaises(ProtectedError):
            ay.delete()

    def test_bulk_queryset_delete_protection(self):
        ay = AcademicYear.objects.create(
            name="2042-2043",
            start_date=datetime.date(2042, 9, 1),
            end_date=datetime.date(2043, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        Classroom.objects.create(name="Grade 6", section="A", academic_year=ay.name)
        with self.assertRaises(ProtectedError):
            AcademicYear.objects.filter(pk=ay.pk).delete()


class AcademicYearAPITests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_user(
            email="admin_ay@test.com",
            password="Password123!",
            role="ADMIN",
            full_name="Admin Test",
        )
        provision_user_permissions(self.admin, "full_admin")
        self.teacher = User.objects.create_user(
            email="teacher_ay@test.com",
            password="Password123!",
            role="TEACHER",
            full_name="Teacher Test",
        )
        provision_user_permissions(self.teacher, "teacher_default")
        self.ay = AcademicYear.objects.filter(name="2026-2027").first()
        if not self.ay:
            self.ay = AcademicYear.objects.create(
                name="2026-2027",
                start_date=datetime.date(2026, 9, 1),
                end_date=datetime.date(2027, 6, 30),
                status="ACTIVE",
                is_current=True,
            )
        else:
            self.ay.start_date = datetime.date(2026, 9, 1)
            self.ay.end_date = datetime.date(2027, 6, 30)
            self.ay.status = "ACTIVE"
            self.ay.is_current = True
            self.ay.is_current_slot = True
            self.ay.save()

    def test_list_academic_years(self):
        self.client.force_authenticate(user=self.admin)
        res = self.client.get("/api/v1/academic-years/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        results = res.data if isinstance(res.data, list) else res.data.get("results", [])
        self.assertTrue(any(y["name"] == "2026-2027" for y in results))

    def test_get_current_academic_year(self):
        self.client.force_authenticate(user=self.teacher)
        res = self.client.get("/api/v1/academic-years/current/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["name"], "2026-2027")
        self.assertTrue(res.data["isCurrent"])

    def test_create_academic_year_by_admin(self):
        self.client.force_authenticate(user=self.admin)
        data = {
            "name": "2027-2028",
            "startDate": "2027-09-01",
            "endDate": "2028-06-30",
            "status": "PLANNED",
            "isCurrent": False,
        }
        res = self.client.post("/api/v1/academic-years/", data, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res.data["name"], "2027-2028")
        self.assertFalse(res.data["isCurrent"])

    def test_create_academic_year_rejected_for_teacher(self):
        self.client.force_authenticate(user=self.teacher)
        data = {
            "name": "2029-2030",
            "startDate": "2029-09-01",
            "endDate": "2030-06-30",
            "status": "PLANNED",
        }
        res = self.client.post("/api/v1/academic-years/", data, format="json")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)

    def test_api_date_overlap_rejection(self):
        self.client.force_authenticate(user=self.admin)
        data = {
            "name": "2026-Overlap",
            "startDate": "2027-01-01",
            "endDate": "2027-12-31",
            "status": "PLANNED",
        }
        res = self.client.post("/api/v1/academic-years/", data, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("overlaps with existing", str(res.data))

    def test_set_current_action(self):
        self.client.force_authenticate(user=self.admin)
        new_year = AcademicYear.objects.create(
            name="2027-2028",
            start_date=datetime.date(2027, 9, 1),
            end_date=datetime.date(2028, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        res = self.client.post(f"/api/v1/academic-years/{new_year.id}/set-current/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertTrue(res.data["isCurrent"])
        self.assertEqual(res.data["status"], "ACTIVE")

        self.ay.refresh_from_db()
        self.assertFalse(self.ay.is_current)
        self.assertIsNone(self.ay.is_current_slot)

    def test_close_current_year_requires_replacement(self):
        self.client.force_authenticate(user=self.admin)
        res = self.client.post(f"/api/v1/academic-years/{self.ay.id}/close/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data.get("code"), "replacement_year_required")

    def test_close_current_year_with_replacement(self):
        self.client.force_authenticate(user=self.admin)
        replacement = AcademicYear.objects.create(
            name="2027-2028",
            start_date=datetime.date(2027, 9, 1),
            end_date=datetime.date(2028, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        res = self.client.post(
            f"/api/v1/academic-years/{self.ay.id}/close/",
            {"replacement_year_id": str(replacement.id)},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["status"], "COMPLETED")
        self.assertFalse(res.data["isCurrent"])

        replacement.refresh_from_db()
        self.assertTrue(replacement.is_current)
        self.assertTrue(replacement.is_current_slot)
        self.assertEqual(replacement.status, "ACTIVE")

    def test_close_current_year_cannot_leave_school_without_operating_year(self):
        self.client.force_authenticate(user=self.admin)
        res = self.client.post(
            f"/api/v1/academic-years/{self.ay.id}/close/",
            {"confirm_no_current_year": True},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data.get("code"), "replacement_year_required")
        self.ay.refresh_from_db()
        self.assertTrue(self.ay.is_current)

    def test_delete_current_year_rejected_by_api(self):
        self.client.force_authenticate(user=self.admin)
        # Ensure no classes
        Classroom.objects.filter(academic_year=self.ay.name).delete()
        res = self.client.delete(f"/api/v1/academic-years/{self.ay.id}/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data.get("code"), "academic_year_has_dependencies")
        self.assertTrue(res.data.get("is_current"))

    def test_delete_with_classes_rejected(self):
        self.client.force_authenticate(user=self.admin)
        non_current = AcademicYear.objects.create(
            name="2028-2029",
            start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2029, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        Classroom.objects.create(name="Grade 1", section="A", academic_year=non_current.name)
        res = self.client.delete(f"/api/v1/academic-years/{non_current.id}/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data.get("code"), "academic_year_has_dependencies")
        self.assertEqual(res.data.get("classes_count"), 1)

    def test_delete_with_examinations_rejected(self):
        self.client.force_authenticate(user=self.admin)
        non_current = AcademicYear.objects.create(
            name="2028-2029",
            start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2029, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        c = Classroom.objects.create(name="Grade 1", section="A", academic_year="2020-2021")
        sub = Subject.objects.create(classroom=c, name="Math")
        Examination.objects.create(
            classroom=c,
            subject=sub,
            exam_type="Midterm",
            academic_year=non_current.name,
            recorded_date=datetime.date(2028, 10, 1),
        )
        res = self.client.delete(f"/api/v1/academic-years/{non_current.id}/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data.get("examinations_count"), 1)

    def test_delete_with_fee_structure_rejected(self):
        self.client.force_authenticate(user=self.admin)
        non_current = AcademicYear.objects.create(
            name="2028-2029",
            start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2029, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        c = Classroom.objects.create(name="Grade 1", section="A", academic_year="2020-2021")
        MonthlyFeeStructure.objects.create(
            classroom=c,
            academic_year=non_current.name,
            effective_from=datetime.date(2028, 9, 1),
        )
        res = self.client.delete(f"/api/v1/academic-years/{non_current.id}/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data.get("monthly_fee_structures_count"), 1)

    def test_delete_with_promotion_history_rejected(self):
        self.client.force_authenticate(user=self.admin)
        non_current = AcademicYear.objects.create(
            name="2028-2029",
            start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2029, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        c1 = Classroom.objects.create(name="Grade 1", section="A", academic_year="2020-2021")
        c2 = Classroom.objects.create(name="Grade 2", section="A", academic_year="2020-2021")
        student = Student.objects.create(
            admission_number="STD-2028-001",
            full_name="Promo Student",
            gender="Male",
            date_of_birth=datetime.date(2012, 1, 1),
            parent_phone="063000000",
            classroom=c1,
            registration_date=datetime.date(2028, 1, 1),
        )
        PromotionHistory.objects.create(
            student=student,
            previous_classroom=c1,
            new_classroom=c2,
            academic_year=non_current.name,
            promoted_date=datetime.date(2028, 9, 1),
            promoted_by=self.admin,
        )
        res = self.client.delete(f"/api/v1/academic-years/{non_current.id}/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data.get("promotions_count"), 1)

    def test_delete_with_system_setting_rejected(self):
        self.client.force_authenticate(user=self.admin)
        non_current = AcademicYear.objects.create(
            name="2028-2029",
            start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2029, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        setting = SystemSetting.load()
        setting.academic_year = non_current.name
        setting.save(update_fields=["academic_year"])
        res = self.client.delete(f"/api/v1/academic-years/{non_current.id}/")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(res.data.get("system_settings_count"), 1)


class ConcurrentAcademicYearTests(TransactionTestCase):
    def test_concurrent_set_current_maintains_single_current_year(self):
        y1 = AcademicYear.objects.create(
            name="2050-2051",
            start_date=datetime.date(2050, 9, 1),
            end_date=datetime.date(2051, 6, 30),
            status="ACTIVE",
            is_current=True,
        )
        y2 = AcademicYear.objects.create(
            name="2051-2052",
            start_date=datetime.date(2051, 9, 1),
            end_date=datetime.date(2052, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        y3 = AcademicYear.objects.create(
            name="2052-2053",
            start_date=datetime.date(2052, 9, 1),
            end_date=datetime.date(2053, 6, 30),
            status="PLANNED",
            is_current=False,
        )

        errors = []

        def activate(year_id):
            try:
                y = AcademicYear.objects.get(pk=year_id)
                y.is_current = True
                y.save()
            except Exception as e:
                errors.append(e)

        threads = [
            threading.Thread(target=activate, args=(y2.id,)),
            threading.Thread(target=activate, args=(y3.id,)),
            threading.Thread(target=activate, args=(y1.id,)),
            threading.Thread(target=activate, args=(y2.id,)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        current_count = AcademicYear.objects.filter(is_current=True).count()
        slot_count = AcademicYear.objects.filter(is_current_slot=True).count()
        self.assertEqual(current_count, 1)
        self.assertEqual(slot_count, 1)
