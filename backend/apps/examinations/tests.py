import datetime
from decimal import Decimal
import uuid
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.test import TestCase
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient

from apps.academics.models import Classroom, Subject, Teacher, TeacherClassAssignment, TeacherSubjectAssignment
from apps.accounts.models import User
from apps.examinations.models import Examination, ExaminationMark, ExaminationStudentSummary
from apps.students.models import Student


class ExaminationRedesignTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin_user = User.objects.create_superuser(
            email="admin.exam@test.com",
            password="StrongPassword123!",
            full_name="Exam Admin",
            role="ADMIN",
        )
        self.teacher_user = User.objects.create_user(
            email="teacher.exam@test.com",
            password="StrongPassword123!",
            full_name="Exam Teacher",
            role="TEACHER",
        )
        self.teacher = Teacher.objects.create(
            full_name="Exam Teacher",
            email="teacher.exam@test.com",
            phone="063-4441122",
            joined_date=datetime.date(2026, 1, 1),
        )
        self.teacher_user.teacher = self.teacher
        self.teacher_user.save()
        self.classroom = Classroom.objects.create(
            name="Grade 1",
            section="A",
            academic_year="2026-2027",
            capacity=30,
        )
        self.math = Subject.objects.create(
            classroom=self.classroom,
            name="Mathematics",
            code="MTH-101",
            max_marks=Decimal("100.00"),
        )
        self.english = Subject.objects.create(
            classroom=self.classroom,
            name="English",
            code="ENG-101",
            max_marks=Decimal("50.00"),
        )
        self.student_1 = Student.objects.create(
            admission_number="STD-2026-001",
            full_name="Amina Warsame",
            gender="Female",
            date_of_birth=datetime.date(2018, 5, 12),
            registration_date=datetime.date(2026, 9, 1),
            classroom=self.classroom,
        )
        self.student_2 = Student.objects.create(
            admission_number="STD-2026-002",
            full_name="Bilal Farah",
            gender="Male",
            date_of_birth=datetime.date(2018, 3, 20),
            registration_date=datetime.date(2026, 9, 1),
            classroom=self.classroom,
        )

        # Teacher assignments
        TeacherClassAssignment.objects.create(teacher=self.teacher, classroom=self.classroom)
        TeacherSubjectAssignment.objects.create(teacher=self.teacher, subject=self.math)

    def test_create_midterm_examination(self):
        exam = Examination.objects.create(
            classroom=self.classroom,
            subject=self.math,
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=datetime.date(2026, 11, 1),
        )
        exam.full_clean()
        self.assertEqual(exam.exam_type, "Midterm")
        self.assertEqual(exam.exam_name, "")
        self.assertEqual(exam.subject, self.math)
        self.assertEqual(exam.max_marks, Decimal("100.00"))
        self.assertIsNone(exam.term)

    def test_create_final_examination(self):
        exam = Examination.objects.create(
            classroom=self.classroom,
            subject=self.math,
            exam_type="Final",
            academic_year="2026-2027",
            recorded_date=datetime.date(2027, 6, 15),
        )
        exam.full_clean()
        self.assertEqual(exam.exam_type, "Final")
        self.assertEqual(exam.exam_name, "")

    def test_create_other_examination_with_custom_name(self):
        exam = Examination.objects.create(
            classroom=self.classroom,
            subject=self.math,
            exam_type="Other",
            exam_name="Quran Examination",
            academic_year="2026-2027",
            recorded_date=datetime.date(2026, 10, 15),
        )
        exam.full_clean()
        self.assertEqual(exam.exam_type, "Other")
        self.assertEqual(exam.exam_name, "Quran Examination")

    def test_reject_other_examination_without_name(self):
        exam = Examination(
            classroom=self.classroom,
            subject=self.math,
            exam_type="Other",
            exam_name="",
            academic_year="2026-2027",
            recorded_date=datetime.date(2026, 10, 15),
        )
        with self.assertRaises(ValidationError) as ctx:
            exam.clean()
        self.assertIn("exam_name", ctx.exception.message_dict)

    def test_reject_negative_marks(self):
        exam = Examination.objects.create(
            classroom=self.classroom,
            subject=self.math,
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=datetime.date(2026, 11, 1),
        )
        mark = ExaminationMark(
            examination=exam,
            student=self.student_1,
            subject=self.math,
            score=Decimal("-5.00"),
        )
        with self.assertRaises(ValidationError):
            mark.full_clean()

    def test_reject_marks_exceeding_max_marks(self):
        exam = Examination.objects.create(
            classroom=self.classroom,
            subject=self.english,  # max_marks = 50.00
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=datetime.date(2026, 11, 1),
        )
        mark = ExaminationMark(
            examination=exam,
            student=self.student_1,
            subject=self.english,
            score=Decimal("55.00"),
        )
        with self.assertRaises(ValidationError):
            mark.full_clean()

    def test_prevent_duplicate_examination_records(self):
        Examination.objects.create(
            classroom=self.classroom,
            subject=self.math,
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=datetime.date(2026, 11, 1),
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Examination.objects.create(
                    classroom=self.classroom,
                    subject=self.math,
                    exam_type="Midterm",
                    academic_year="2026-2027",
                    recorded_date=datetime.date(2026, 11, 2),
                )

    def test_prevent_duplicate_student_marks_for_same_examination(self):
        exam = Examination.objects.create(
            classroom=self.classroom,
            subject=self.math,
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=datetime.date(2026, 11, 1),
        )
        ExaminationMark.objects.create(
            examination=exam,
            student=self.student_1,
            subject=self.math,
            score=Decimal("85.50"),
        )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                ExaminationMark.objects.create(
                    examination=exam,
                    student=self.student_1,
                    subject=self.math,
                    score=Decimal("90.00"),
                )

    def test_save_marks_api_single_subject_isolation(self):
        self.client.force_authenticate(user=self.admin_user)
        url = "/api/v1/examinations/save-marks/"

        # Save Math marks
        math_payload = {
            "classId": str(self.classroom.id),
            "subjectId": str(self.math.id),
            "examType": "Midterm",
            "academicYear": "2026-2027",
            "marks": {
                str(self.student_1.id): "85.50",
                str(self.student_2.id): "92.00",
            },
        }
        res_math = self.client.post(url, math_payload, format="json")
        self.assertEqual(res_math.status_code, status.HTTP_200_OK)
        self.assertEqual(res_math.data["savedMarks"], 2)

        # Save English marks
        eng_payload = {
            "classId": str(self.classroom.id),
            "subjectId": str(self.english.id),
            "examType": "Midterm",
            "academicYear": "2026-2027",
            "marks": {
                str(self.student_1.id): "44.00",
                str(self.student_2.id): "48.50",
            },
        }
        res_eng = self.client.post(url, eng_payload, format="json")
        self.assertEqual(res_eng.status_code, status.HTTP_200_OK)
        self.assertEqual(res_eng.data["savedMarks"], 2)

        # Verify Math marks were NOT overwritten or deleted
        math_marks = ExaminationMark.objects.filter(subject=self.math).order_by("student__admission_number")
        self.assertEqual(math_marks.count(), 2)
        self.assertEqual(math_marks[0].score, Decimal("85.50"))
        self.assertEqual(math_marks[1].score, Decimal("92.00"))

        # Verify English marks exist separately
        eng_marks = ExaminationMark.objects.filter(subject=self.english).order_by("student__admission_number")
        self.assertEqual(eng_marks.count(), 2)
        self.assertEqual(eng_marks[0].score, Decimal("44.00"))
        self.assertEqual(eng_marks[1].score, Decimal("48.50"))

    def test_save_marks_api_rejects_other_without_name(self):
        self.client.force_authenticate(user=self.admin_user)
        url = "/api/v1/examinations/save-marks/"
        payload = {
            "classId": str(self.classroom.id),
            "subjectId": str(self.math.id),
            "examType": "Other",
            "examName": "",
            "academicYear": "2026-2027",
            "marks": {str(self.student_1.id): "75.00"},
        }
        res = self.client.post(url, payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Examination Name is required", res.data["error"])

    def test_save_marks_api_rejects_exceeding_max_marks(self):
        self.client.force_authenticate(user=self.admin_user)
        url = "/api/v1/examinations/save-marks/"
        payload = {
            "classId": str(self.classroom.id),
            "subjectId": str(self.english.id),  # max = 50.00
            "examType": "Midterm",
            "academicYear": "2026-2027",
            "marks": {str(self.student_1.id): "55.00"},
        }
        res = self.client.post(url, payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("exceeds maximum marks", res.data["error"])

    def test_save_marks_api_rejects_negative_marks(self):
        self.client.force_authenticate(user=self.admin_user)
        url = "/api/v1/examinations/save-marks/"
        payload = {
            "classId": str(self.classroom.id),
            "subjectId": str(self.math.id),
            "examType": "Midterm",
            "academicYear": "2026-2027",
            "marks": {str(self.student_1.id): "-10.00"},
        }
        res = self.client.post(url, payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("Negative marks are not allowed", res.data["error"])

    def test_historical_marks_preservation(self):
        # Create a historical Term 1 record
        legacy_exam = Examination.objects.create(
            classroom=self.classroom,
            subject=self.math,
            exam_type="Midterm",
            academic_year="2025-2026",
            term="Term 1",
            recorded_date=datetime.date(2025, 11, 1),
        )
        legacy_mark = ExaminationMark.objects.create(
            examination=legacy_exam,
            student=self.student_1,
            subject=self.math,
            score=Decimal("88.00"),
        )

        # Ensure legacy record can be fetched and term is preserved
        self.client.force_authenticate(user=self.admin_user)
        res = self.client.get(f"/api/v1/examinations/historical/?student_id={self.student_1.id}")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.data
        self.assertTrue(any(m["score"] == 88.0 for m in data))

    def test_midterm_and_final_classification_separation(self):
        self.client.force_authenticate(user=self.admin_user)
        url = "/api/v1/examinations/save-marks/"

        # 1. Enter Midterm marks only
        mid_payload = {
            "classId": str(self.classroom.id),
            "subjectId": str(self.math.id),
            "examType": "Midterm",
            "academicYear": "2026-2027",
            "marks": {str(self.student_1.id): "85.00", str(self.student_2.id): "92.00"},
        }
        res_mid = self.client.post(url, mid_payload, format="json")
        self.assertEqual(res_mid.status_code, status.HTTP_200_OK)
        self.assertEqual(res_mid.data["examination"]["exam_type"], "Midterm")

        # 2. Confirm Midterm query returns exam and Final query returns nothing
        res_list_mid = self.client.get(f"/api/v1/examinations/?classroom={self.classroom.id}&exam_type=Midterm")
        self.assertEqual(res_list_mid.status_code, status.HTTP_200_OK)
        exams_mid = res_list_mid.data if isinstance(res_list_mid.data, list) else res_list_mid.data.get("results", [])
        self.assertEqual(len(exams_mid), 1)
        self.assertEqual(exams_mid[0]["exam_type"], "Midterm")

        res_list_fin = self.client.get(f"/api/v1/examinations/?classroom={self.classroom.id}&exam_type=Final")
        self.assertEqual(res_list_fin.status_code, status.HTTP_200_OK)
        exams_fin = res_list_fin.data if isinstance(res_list_fin.data, list) else res_list_fin.data.get("results", [])
        self.assertEqual(len(exams_fin), 0)

        # 3. Enter Final marks
        fin_payload = {
            "classId": str(self.classroom.id),
            "subjectId": str(self.math.id),
            "examType": "Final",
            "academicYear": "2026-2027",
            "marks": {str(self.student_1.id): "75.00", str(self.student_2.id): "88.00"},
        }
        res_fin = self.client.post(url, fin_payload, format="json")
        self.assertEqual(res_fin.status_code, status.HTTP_200_OK)
        self.assertEqual(res_fin.data["examination"]["exam_type"], "Final")

        # 4. Confirm both exist separately
        res_list_fin2 = self.client.get(f"/api/v1/examinations/?classroom={self.classroom.id}&exam_type=Final")
        exams_fin2 = res_list_fin2.data if isinstance(res_list_fin2.data, list) else res_list_fin2.data.get("results", [])
        self.assertEqual(len(exams_fin2), 1)
        self.assertEqual(exams_fin2[0]["exam_type"], "Final")

        # 5. Case-insensitivity check (midterm -> Midterm)
        res_list_case = self.client.get(f"/api/v1/examinations/?classroom={self.classroom.id}&exam_type=midterm")
        exams_case = res_list_case.data if isinstance(res_list_case.data, list) else res_list_case.data.get("results", [])
        self.assertEqual(len(exams_case), 1)
