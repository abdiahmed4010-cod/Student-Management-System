"""
Regression Test Suite for AL-IMAAMA Security Audit Remediation (Priority 1)
Covers SEC-02, SEC-03, SEC-04, and SEC-07.
"""

from datetime import date
from django.contrib.auth import get_user_model
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from apps.academics.models import Classroom, Subject, Teacher, TeacherClassAssignment, TeacherSubjectAssignment
from apps.accounts.rbac import provision_user_permissions
from apps.attendance.models import AttendanceRecord
from apps.examinations.models import Examination, ExaminationMark
from apps.students.models import Student

User = get_user_model()


@override_settings(
    REST_FRAMEWORK={
        "DEFAULT_AUTHENTICATION_CLASSES": (
            "rest_framework_simplejwt.authentication.JWTAuthentication",
        ),
        "DEFAULT_THROTTLE_RATES": {
            "auth_token": "1000/min",
            "auth_token_refresh": "1000/min",
            "auth_token_verify": "1000/min",
        },
    }
)
class SecurityRemediationP1Tests(APITestCase):
    def setUp(self):
        # 1. Create Teacher 1 (assigned to Grade 1)
        self.teacher_one = Teacher.objects.create(
            full_name="Ustadh Hassan Omar",
            email="hassan.omar@alimaama.test",
            phone="063-1112233",
            specialization="Fiqh",
            joined_date=date(2026, 9, 1),
        )
        self.user_teacher_one = User.objects.create_user(
            email="hassan.omar@alimaama.test",
            password="StrongTeacherPass!2026",
            full_name="Ustadh Hassan Omar",
            role="TEACHER",
            teacher=self.teacher_one,
        )
        provision_user_permissions(self.user_teacher_one, "teacher_default")

        # 2. Create Classroom 1 (assigned to Teacher 1)
        self.class_one = Classroom.objects.create(
            name="Grade 1",
            section="A",
            academic_year="2026-2027",
            teacher=self.teacher_one,
        )
        TeacherClassAssignment.objects.create(
            teacher=self.teacher_one,
            classroom=self.class_one,
        )
        self.student_one = Student.objects.create(
            admission_number="STD-2026-001",
            full_name="Ahmed Abdi",
            classroom=self.class_one,
            date_of_birth=date(2018, 5, 10),
            registration_date=date(2026, 9, 1),
            gender="Male",
            parent_phone="063-4001122",
        )

        # 3. Create Teacher 2 (assigned to Grade 2 only)
        self.teacher_two = Teacher.objects.create(
            full_name="Ustadha Halima Farah",
            email="halima.farah@alimaama.test",
            phone="063-4445566",
            specialization="Arabic",
            joined_date=date(2026, 9, 1),
        )
        self.user_teacher_two = User.objects.create_user(
            email="halima.farah@alimaama.test",
            password="StrongTeacherPass!2026",
            full_name="Ustadha Halima Farah",
            role="TEACHER",
            teacher=self.teacher_two,
        )
        provision_user_permissions(self.user_teacher_two, "teacher_default")

        self.class_two = Classroom.objects.create(
            name="Grade 2",
            section="A",
            academic_year="2026-2027",
            teacher=self.teacher_two,
        )
        TeacherClassAssignment.objects.create(
            teacher=self.teacher_two,
            classroom=self.class_two,
        )
        self.student_two = Student.objects.create(
            admission_number="STD-2026-002",
            full_name="Fatima Jama",
            classroom=self.class_two,
            date_of_birth=date(2017, 4, 15),
            registration_date=date(2026, 9, 1),
            gender="Female",
            parent_phone="063-4003344",
        )

        # 4. Create Subject for Grade 1
        self.subject_one = Subject.objects.create(
            name="Fiqh",
            code="FIQH-1",
            classroom=self.class_one,
            max_marks=100,
        )
        TeacherSubjectAssignment.objects.create(
            teacher=self.teacher_one,
            subject=self.subject_one,
        )

    # =========================================================================
    # SEC-02: Attendance BOLA Tests
    # =========================================================================

    def test_sec02_teacher_cannot_submit_batch_attendance_for_unassigned_class(self):
        """Teacher 1 attempting batch attendance for Grade 2 (assigned to Teacher 2) must return 403."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/attendance/batch/",
            {
                "classId": str(self.class_two.id),
                "date": "2026-11-30",
                "studentStatusMap": {str(self.student_two.id): "Present"},
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("not assigned", str(response.data))
        # Ensure no attendance record was created
        self.assertFalse(AttendanceRecord.objects.filter(student=self.student_two).exists())

    def test_sec02_teacher_cannot_include_student_from_different_class_in_batch(self):
        """Teacher 1 cannot mark attendance for Student 2 under Class 1."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/attendance/batch/",
            {
                "classId": str(self.class_one.id),
                "date": "2026-11-30",
                "studentStatusMap": {str(self.student_two.id): "Present"},
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("not enrolled", str(response.data))

    def test_sec02_teacher_can_submit_batch_attendance_for_assigned_class_and_student(self):
        """Teacher 1 submitting attendance for assigned Class 1 and Student 1 succeeds."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/attendance/batch/",
            {
                "classId": str(self.class_one.id),
                "date": "2026-11-30",
                "studentStatusMap": {str(self.student_one.id): "Present"},
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        rec = AttendanceRecord.objects.filter(student=self.student_one, date="2026-11-30").first()
        self.assertIsNotNone(rec)
        self.assertEqual(rec.status, "Present")
        self.assertEqual(rec.teacher, self.teacher_one)

    # =========================================================================
    # SEC-03: Attendance "Excused" Status Privilege Tests
    # =========================================================================

    def test_sec03_teacher_cannot_mark_excused_via_batch_endpoint(self):
        """Teachers cannot mark attendance as Excused in batch endpoint."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/attendance/batch/",
            {
                "classId": str(self.class_one.id),
                "date": "2026-11-30",
                "studentStatusMap": {str(self.student_one.id): "Excused"},
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("not authorized to mark attendance as Excused", str(response.data))

    def test_sec03_teacher_cannot_mark_excused_via_single_record_create(self):
        """Teachers cannot mark attendance as Excused via standard POST /api/v1/attendance/."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/attendance/",
            {
                "classroom": str(self.class_one.id),
                "student": str(self.student_one.id),
                "date": "2026-11-30",
                "status": "Excused",
                "excused_reason": "Family emergency",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("not authorized to mark attendance as Excused", str(response.data))

    def test_sec03_teacher_identity_is_forced_from_authenticated_user(self):
        """Teacher cannot spoof another teacher by supplying a different teacher ID."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/attendance/",
            {
                "classroom": str(self.class_one.id),
                "student": str(self.student_one.id),
                "teacher": str(self.teacher_two.id),  # Spoofing Teacher 2
                "date": "2026-11-30",
                "status": "Present",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        rec = AttendanceRecord.objects.get(id=response.data["id"])
        # Forced to Teacher 1 regardless of payload
        self.assertEqual(rec.teacher, self.teacher_one)

    # =========================================================================
    # SEC-04: Examination Marks Deletion Prevention Tests
    # =========================================================================

    def test_sec04_teacher_cannot_delete_existing_mark_via_empty_save_marks(self):
        """Empty or null mark submissions must NOT delete existing examination records."""
        exam = Examination.objects.create(
            classroom=self.class_one,
            subject=self.subject_one,
            exam_type="Midterm",
            academic_year="2026-2027",
            max_marks=100,
            recorded_date=date(2026, 10, 1),
        )
        existing_mark = ExaminationMark.objects.create(
            examination=exam,
            student=self.student_one,
            subject=self.subject_one,
            score=88.50,
            recorded_by=self.teacher_one,
        )

        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/examinations/save-marks/",
            {
                "classId": str(self.class_one.id),
                "subjectId": str(self.subject_one.id),
                "examType": "Midterm",
                "academicYear": "2026-2027",
                "marks": {str(self.student_one.id): ""},
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("not authorized to delete existing examination marks", str(response.data))
        # Verify mark is intact in database
        self.assertTrue(ExaminationMark.objects.filter(id=existing_mark.id).exists())
        self.assertEqual(ExaminationMark.objects.get(id=existing_mark.id).score, 88.50)

    def test_sec04_teacher_can_update_existing_mark(self):
        """Updating an existing mark with a valid numeric score succeeds."""
        exam = Examination.objects.create(
            classroom=self.class_one,
            subject=self.subject_one,
            exam_type="Midterm",
            academic_year="2026-2027",
            max_marks=100,
            recorded_date=date(2026, 10, 1),
        )
        existing_mark = ExaminationMark.objects.create(
            examination=exam,
            student=self.student_one,
            subject=self.subject_one,
            score=70.00,
            recorded_by=self.teacher_one,
        )

        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/examinations/save-marks/",
            {
                "classId": str(self.class_one.id),
                "subjectId": str(self.subject_one.id),
                "examType": "Midterm",
                "academicYear": "2026-2027",
                "marks": {str(self.student_one.id): "95"},
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        existing_mark.refresh_from_db()
        self.assertEqual(existing_mark.score, 95.00)
