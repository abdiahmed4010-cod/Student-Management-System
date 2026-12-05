import datetime
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import IntegrityError
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.academics.models import Classroom, Teacher, TeacherClassAssignment
from apps.accounts.models import UserPermission
from apps.attendance.models import AttendanceRecord
from apps.students.models import Student

User = get_user_model()


class AttendanceAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin_user = User.objects.create_superuser(
            email="admin.att@test.com",
            password="StrongPassword123!",
            full_name="Attendance Admin",
            role="ADMIN",
        )
        self.teacher = Teacher.objects.create(
            full_name="Teacher Hassan",
            email="hassan@test.com",
            phone="063-4411223",
            joined_date=datetime.date(2025, 1, 1),
        )
        self.teacher_user = User.objects.create_user(
            email="hassan@test.com",
            password="StrongPassword123!",
            full_name="Teacher Hassan",
            role="TEACHER",
            teacher=self.teacher,
        )
        UserPermission.objects.create(
            user=self.teacher_user,
            module="attendance",
            can_view=True,
            can_add=True,
            can_edit=True,
        )
        self.classroom = Classroom.objects.create(
            name="Grade 1",
            section="A",
            academic_year="2026-2027",
            capacity=30,
        )
        TeacherClassAssignment.objects.create(
            teacher=self.teacher,
            classroom=self.classroom,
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

    def test_save_attendance_batch_as_admin(self):
        self.client.force_authenticate(user=self.admin_user)
        payload = {
            "classId": str(self.classroom.id),
            "date": "2026-11-28",
            "studentStatusMap": {
                str(self.student_1.id): "Present",
                str(self.student_2.id): "Excused",
            },
            "excusedReasons": {
                str(self.student_2.id): "Medical appointment documented by doctor",
            },
        }
        res = self.client.post("/api/v1/attendance/batch/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["success"], True)
        self.assertEqual(res.data["count"], 2)

        # Verify DB records
        r1 = AttendanceRecord.objects.get(student=self.student_1, date="2026-11-28")
        self.assertEqual(r1.status, "Present")
        self.assertIsNone(r1.excused_reason)

        r2 = AttendanceRecord.objects.get(student=self.student_2, date="2026-11-28")
        self.assertEqual(r2.status, "Excused")
        self.assertEqual(r2.excused_reason, "Medical appointment documented by doctor")

    def test_save_attendance_batch_as_teacher_rejects_excused(self):
        self.client.force_authenticate(user=self.teacher_user)
        payload = {
            "classId": str(self.classroom.id),
            "date": "2026-11-28",
            "studentStatusMap": {
                str(self.student_1.id): "Excused",
            },
        }
        res = self.client.post("/api/v1/attendance/batch/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertIn("not authorized", res.data["error"])

    def test_attendance_list_and_filters(self):
        self.client.force_authenticate(user=self.admin_user)
        AttendanceRecord.objects.create(
            student=self.student_1,
            classroom=self.classroom,
            date=datetime.date(2026, 11, 28),
            status="Present",
        )
        AttendanceRecord.objects.create(
            student=self.student_2,
            classroom=self.classroom,
            date=datetime.date(2026, 11, 28),
            status="Absent",
        )

        res = self.client.get("/api/v1/attendance/?date=2026-11-28")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.data if isinstance(res.data, list) else res.data.get("results", [])
        self.assertEqual(len(data), 2)
        self.assertEqual(data[0]["studentAdmissionNumber"], "STD-2026-001")

        # Filter by student admission number
        res_adm = self.client.get(f"/api/v1/attendance/?student_id={self.student_1.admission_number}")
        self.assertEqual(res_adm.status_code, status.HTTP_200_OK)
        data_adm = res_adm.data if isinstance(res_adm.data, list) else res_adm.data.get("results", [])
        self.assertEqual(len(data_adm), 1)
        self.assertEqual(data_adm[0]["status"], "Present")

    def test_attendance_sessions_aggregation(self):
        self.client.force_authenticate(user=self.admin_user)
        AttendanceRecord.objects.create(
            student=self.student_1,
            classroom=self.classroom,
            date=datetime.date(2026, 11, 28),
            status="Present",
        )
        AttendanceRecord.objects.create(
            student=self.student_2,
            classroom=self.classroom,
            date=datetime.date(2026, 11, 28),
            status="Absent",
        )

        res = self.client.get("/api/v1/attendance/sessions/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.data
        self.assertEqual(len(data), 1)
        session = data[0]
        self.assertEqual(session["presentCount"], 1)
        self.assertEqual(session["absentCount"], 1)
        self.assertEqual(session["totalStudents"], 2)
