"""
DEP-12: Teacher QuerySet Isolation, BOLA/IDOR & Data Scoping Security Test Suite.

Covers:
- Student queryset, search, pagination, PII minimization, and BOLA/IDOR isolation.
- Classroom, Subject, and Teacher profile scoping & cross-teacher BOLA/IDOR.
- Attendance read/write isolation, mixed-batch atomic rollback, zero cross-class PII leak,
  and teacher impersonation prevention.
- Examination, marks, historical results isolation, unassigned subject denial, unauthorized
  academic year denial, and atomic historical-mark protection.
- Dashboard metrics scoping, query-param manipulation resistance, and financial denial.
- Unassigned, unlinked, and deactivated Teacher profile fail-closed behavior.
- ADMIN full/granular permission regression protection.
"""

from datetime import date
from decimal import Decimal

from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from apps.academics.models import (
    AcademicYear,
    Classroom,
    Subject,
    Teacher,
    TeacherClassAssignment,
    TeacherSubjectAssignment,
)
from apps.accounts.models import User, UserPermission
from apps.accounts.rbac import provision_user_permissions
from apps.attendance.models import AttendanceRecord
from apps.examinations.models import Examination, ExaminationMark
from apps.students.models import Student


class TestDEP12TeacherDataScoping(TestCase):
    def setUp(self):
        self.pw = "Dep12StrongPass!2026"

        # Academic years
        self.ay_current = AcademicYear.objects.filter(is_current=True).first()
        if not self.ay_current:
            self.ay_current = AcademicYear.objects.create(
                name="2026-2027",
                start_date=date(2026, 9, 1),
                end_date=date(2027, 6, 30),
                status="ACTIVE",
                is_current=True,
            )
        self.ay_old = AcademicYear.objects.create(
            name="2025-2026",
            start_date=date(2025, 9, 1),
            end_date=date(2026, 6, 30),
            status="COMPLETED",
            is_current=False,
        )

        # Admins
        self.superuser = User.objects.create_superuser(
            email="dep12.su@alimaama.test",
            password=self.pw,
            full_name="DEP12 Superuser",
        )
        provision_user_permissions(self.superuser, profile_name="full_admin")

        self.admin_full = User.objects.create_user(
            email="dep12.admin@alimaama.test",
            password=self.pw,
            full_name="DEP12 Full Admin",
            role="ADMIN",
        )
        provision_user_permissions(self.admin_full, profile_name="full_admin")

        self.admin_unprov = User.objects.create_user(
            email="dep12.unprov@alimaama.test",
            password=self.pw,
            full_name="DEP12 Unprovisioned Admin",
            role="ADMIN",
        )
        UserPermission.objects.filter(user=self.admin_unprov).delete()

        # Teachers
        self.teacher_a = Teacher.objects.create(
            full_name="Ustadh Ahmad",
            email="dep12.ta@alimaama.test",
            phone="063-1000001",
            specialization="Quran",
            joined_date=date(2025, 1, 1),
            account_status="Active",
        )
        self.teacher_a_user = User.objects.create_user(
            email="dep12.ta@alimaama.test",
            password=self.pw,
            full_name="Ustadh Ahmad",
            role="TEACHER",
            teacher=self.teacher_a,
        )
        provision_user_permissions(self.teacher_a_user, profile_name="teacher_default")

        self.teacher_b = Teacher.objects.create(
            full_name="Ustadha Maryam",
            email="dep12.tb@alimaama.test",
            phone="063-1000002",
            specialization="Fiqh",
            joined_date=date(2025, 1, 1),
            account_status="Active",
        )
        self.teacher_b_user = User.objects.create_user(
            email="dep12.tb@alimaama.test",
            password=self.pw,
            full_name="Ustadha Maryam",
            role="TEACHER",
            teacher=self.teacher_b,
        )
        provision_user_permissions(self.teacher_b_user, profile_name="teacher_default")

        # Unassigned, unlinked, and deactivated teacher accounts
        self.teacher_unassigned_profile = Teacher.objects.create(
            full_name="Ustadh Unassigned",
            email="dep12.unassigned@alimaama.test",
            phone="063-1000003",
            specialization="History",
            joined_date=date(2025, 1, 1),
            account_status="Active",
        )
        self.teacher_unassigned_user = User.objects.create_user(
            email="dep12.unassigned@alimaama.test",
            password=self.pw,
            full_name="Ustadh Unassigned",
            role="TEACHER",
            teacher=self.teacher_unassigned_profile,
        )
        provision_user_permissions(self.teacher_unassigned_user, profile_name="teacher_default")

        self.teacher_unlinked_user = User.objects.create_user(
            email="dep12.unlinked@alimaama.test",
            password=self.pw,
            full_name="Unlinked Teacher",
            role="TEACHER",
            teacher=None,
        )
        provision_user_permissions(self.teacher_unlinked_user, profile_name="teacher_default")

        self.teacher_inactive_profile = Teacher.objects.create(
            full_name="Deactivated Profile Teacher",
            email="dep12.inactive@alimaama.test",
            phone="063-1000004",
            specialization="Tajweed",
            joined_date=date(2025, 1, 1),
            account_status="Deactivated",
        )
        self.teacher_inactive_user = User.objects.create_user(
            email="dep12.inactive@alimaama.test",
            password=self.pw,
            full_name="Deactivated Profile Teacher",
            role="TEACHER",
            teacher=self.teacher_inactive_profile,
        )
        provision_user_permissions(self.teacher_inactive_user, profile_name="teacher_default")

        # Classrooms
        self.class_a = Classroom.objects.create(
            name="Class A",
            section="A",
            academic_year=self.ay_current.name,
            capacity=30,
            teacher=self.teacher_a,
        )
        TeacherClassAssignment.objects.create(teacher=self.teacher_a, classroom=self.class_a)
        TeacherClassAssignment.objects.create(teacher=self.teacher_inactive_profile, classroom=self.class_a)

        self.class_b = Classroom.objects.create(
            name="Class B",
            section="B",
            academic_year=self.ay_current.name,
            capacity=30,
            teacher=self.teacher_b,
        )
        TeacherClassAssignment.objects.create(teacher=self.teacher_b, classroom=self.class_b)

        self.class_b_old = Classroom.objects.create(
            name="Class B Archive",
            section="Z",
            academic_year=self.ay_old.name,
            capacity=30,
            teacher=self.teacher_b,
        )
        TeacherClassAssignment.objects.create(teacher=self.teacher_b, classroom=self.class_b_old)

        # Subjects
        self.subj_a_quran = Subject.objects.create(
            classroom=self.class_a, name="Quran", code="QRN-A", max_marks=100
        )
        self.subj_a_arabic = Subject.objects.create(
            classroom=self.class_a, name="Arabic", code="ARB-A", max_marks=100
        )
        self.subj_b_fiqh = Subject.objects.create(
            classroom=self.class_b, name="Fiqh", code="FQH-B", max_marks=100
        )
        self.subj_b_old = Subject.objects.create(
            classroom=self.class_b_old, name="History", code="HST-OLD", max_marks=100
        )

        # Teacher A teaches ONLY Quran in Class A (NOT Arabic in Class A, NOT Fiqh in Class B)
        TeacherSubjectAssignment.objects.create(teacher=self.teacher_a, subject=self.subj_a_quran)
        # Teacher B teaches Fiqh in Class B, Arabic in Class A (co-teacher without Class A assignment? Keep B in B + old)
        TeacherSubjectAssignment.objects.create(teacher=self.teacher_b, subject=self.subj_b_fiqh)
        TeacherSubjectAssignment.objects.create(teacher=self.teacher_b, subject=self.subj_b_old)
        TeacherSubjectAssignment.objects.create(teacher=self.teacher_inactive_profile, subject=self.subj_a_quran)

        # Students
        self.student_a1 = Student.objects.create(
            admission_number="STD-2026-1201",
            full_name="Yusuf Alpha",
            gender="Male",
            date_of_birth=date(2016, 1, 10),
            parent_phone="063-9111111",
            classroom=self.class_a,
            registration_date=date(2026, 9, 1),
        )
        self.student_a2 = Student.objects.create(
            admission_number="STD-2026-1202",
            full_name="Aisha Alpha",
            gender="Female",
            date_of_birth=date(2016, 2, 12),
            parent_phone="063-9111112",
            classroom=self.class_a,
            registration_date=date(2026, 9, 1),
        )
        self.student_b1 = Student.objects.create(
            admission_number="STD-2026-1203",
            full_name="Khadija SecretBeta",
            gender="Female",
            date_of_birth=date(2016, 3, 15),
            parent_phone="063-9222221",
            classroom=self.class_b,
            registration_date=date(2026, 9, 1),
        )
        self.student_b_old = Student.objects.create(
            admission_number="STD-2025-1204",
            full_name="Omar OldYear",
            gender="Male",
            date_of_birth=date(2015, 4, 20),
            parent_phone="063-9222222",
            classroom=self.class_b_old,
            registration_date=date(2025, 9, 1),
        )

        # Attendance
        self.att_a = AttendanceRecord.objects.create(
            student=self.student_a1,
            classroom=self.class_a,
            teacher=self.teacher_a,
            date=date.today(),
            status="Present",
        )
        self.att_b = AttendanceRecord.objects.create(
            student=self.student_b1,
            classroom=self.class_b,
            teacher=self.teacher_b,
            date=date.today(),
            status="Present",
        )

        # Examinations & Marks
        self.exam_a_quran = Examination.objects.create(
            classroom=self.class_a,
            subject=self.subj_a_quran,
            exam_type="Midterm",
            academic_year=self.ay_current.name,
            max_marks=Decimal("100.00"),
            recorded_date=date(2026, 10, 10),
        )
        self.mark_a2 = ExaminationMark.objects.create(
            examination=self.exam_a_quran,
            student=self.student_a2,
            subject=self.subj_a_quran,
            score=Decimal("88.00"),
            recorded_by=self.teacher_a,
        )
        self.exam_a_arabic = Examination.objects.create(
            classroom=self.class_a,
            subject=self.subj_a_arabic,
            exam_type="Midterm",
            academic_year=self.ay_current.name,
            max_marks=Decimal("100.00"),
            recorded_date=date(2026, 10, 11),
        )
        self.mark_a_arabic = ExaminationMark.objects.create(
            examination=self.exam_a_arabic,
            student=self.student_a1,
            subject=self.subj_a_arabic,
            score=Decimal("92.00"),
            recorded_by=self.teacher_b,
        )
        self.exam_b_fiqh = Examination.objects.create(
            classroom=self.class_b,
            subject=self.subj_b_fiqh,
            exam_type="Midterm",
            academic_year=self.ay_current.name,
            max_marks=Decimal("100.00"),
            recorded_date=date(2026, 10, 12),
        )
        self.mark_b1 = ExaminationMark.objects.create(
            examination=self.exam_b_fiqh,
            student=self.student_b1,
            subject=self.subj_b_fiqh,
            score=Decimal("79.00"),
            recorded_by=self.teacher_b,
        )

    def _client_as(self, user) -> APIClient:
        c = APIClient()
        c.force_authenticate(user=user)
        return c

    def _rows(self, resp):
        if isinstance(resp.data, list):
            return resp.data
        return resp.data.get("results", [])

    def test_student_queryset_search_pagination_pii_and_bola_isolation(self):
        client_a = self._client_as(self.teacher_a_user)

        # List returns ONLY Class A students
        r_list = client_a.get("/api/v1/students/")
        self.assertEqual(r_list.status_code, status.HTTP_200_OK)
        ids = {row["id"] for row in self._rows(r_list)}
        self.assertEqual(ids, {str(self.student_a1.id), str(self.student_a2.id)})

        # Parent contact PII is NOT exposed to TEACHER
        for row in self._rows(r_list):
            self.assertNotIn("parent_phone", row)
            self.assertNotIn("parentPhone", row)

        # Direct BOLA/IDOR lookup for Teacher B's student -> 404
        self.assertEqual(client_a.get(f"/api/v1/students/{self.student_b1.id}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(client_a.get(f"/api/v1/students/{self.student_b_old.id}/").status_code, status.HTTP_404_NOT_FOUND)

        # Query-param manipulation (?class_id, ?search, ?academic_year) cannot expand scope
        self.assertEqual(self._rows(client_a.get(f"/api/v1/students/?class_id={self.class_b.id}")), [])
        self.assertEqual(self._rows(client_a.get("/api/v1/students/?search=SecretBeta")), [])
        self.assertEqual(self._rows(client_a.get(f"/api/v1/students/?academic_year={self.ay_old.name}")), [])

        # Search works within authorized scope
        r_search = client_a.get("/api/v1/students/?search=Yusuf")
        self.assertEqual([row["id"] for row in self._rows(r_search)], [str(self.student_a1.id)])

        # Pagination preserves scope across every page
        p1 = client_a.get("/api/v1/students/?page=1&page_size=1")
        p2 = client_a.get("/api/v1/students/?page=2&page_size=1")
        self.assertEqual(p1.data["count"], 2)
        paged_ids = {self._rows(p1)[0]["id"], self._rows(p2)[0]["id"]}
        self.assertEqual(paged_ids, {str(self.student_a1.id), str(self.student_a2.id)})

        # Admin-only student endpoints denied to TEACHER
        self.assertEqual(client_a.get("/api/v1/students/next-id/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(client_a.get("/api/v1/students/promotions/").status_code, status.HTTP_403_FORBIDDEN)

    def test_classroom_subject_and_teacher_profile_scoping_and_bola(self):
        client_a = self._client_as(self.teacher_a_user)

        # Classrooms: ONLY Class A
        r_cls = client_a.get("/api/v1/classes/")
        self.assertEqual({r["id"] for r in self._rows(r_cls)}, {str(self.class_a.id)})
        self.assertEqual(client_a.get(f"/api/v1/classes/{self.class_b.id}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self._rows(client_a.get(f"/api/v1/classes/?academic_year={self.ay_old.name}")), [])

        # Subjects: ONLY assigned subject (Quran in Class A); NOT Arabic in Class A, NOT Fiqh in Class B
        r_sub = client_a.get("/api/v1/subjects/")
        self.assertEqual({r["id"] for r in self._rows(r_sub)}, {str(self.subj_a_quran.id)})
        self.assertEqual(client_a.get(f"/api/v1/subjects/{self.subj_a_arabic.id}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(client_a.get(f"/api/v1/subjects/{self.subj_b_fiqh.id}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self._rows(client_a.get(f"/api/v1/subjects/?class_id={self.class_b.id}")), [])

        # Teachers: ONLY Teacher A's own profile (no peer emails/phones/assignments)
        r_tch = client_a.get("/api/v1/teachers/")
        self.assertEqual({r["id"] for r in self._rows(r_tch)}, {str(self.teacher_a.id)})
        self.assertEqual(client_a.get(f"/api/v1/teachers/{self.teacher_b.id}/").status_code, status.HTTP_404_NOT_FOUND)

    def test_attendance_isolation_mixed_batch_atomicity_and_impersonation_prevention(self):
        client_a = self._client_as(self.teacher_a_user)

        # Read isolation
        r_list = client_a.get("/api/v1/attendance/")
        self.assertEqual({r["id"] for r in self._rows(r_list)}, {str(self.att_a.id)})
        self.assertEqual(client_a.get(f"/api/v1/attendance/{self.att_b.id}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(self._rows(client_a.get(f"/api/v1/attendance/?class_id={self.class_b.id}")), [])
        self.assertEqual(self._rows(client_a.get(f"/api/v1/attendance/?student_id={self.student_b1.id}")), [])

        # Single-record BOLA create for Teacher B's class/student -> 403
        r_bola_create = client_a.post(
            "/api/v1/attendance/",
            {
                "student": str(self.student_b1.id),
                "classroom": str(self.class_b.id),
                "date": "2026-11-15",
                "status": "Present",
            },
            format="json",
        )
        self.assertEqual(r_bola_create.status_code, status.HTTP_403_FORBIDDEN)

        # Impersonation attempt: forging teacher=teacher_b.id on Class A forces teacher=teacher_a
        r_imp = client_a.post(
            "/api/v1/attendance/",
            {
                "student": str(self.student_a2.id),
                "classroom": str(self.class_a.id),
                "teacher": str(self.teacher_b.id),
                "date": "2026-11-16",
                "status": "Present",
            },
            format="json",
        )
        self.assertEqual(r_imp.status_code, status.HTTP_201_CREATED)
        created_att = AttendanceRecord.objects.get(student=self.student_a2, date="2026-11-16")
        self.assertEqual(created_att.teacher_id, self.teacher_a.id)

        # Mixed batch containing authorized student_a2 AND unauthorized student_b1:
        # Must fail atomically (403), commit ZERO rows, and NEVER leak student_b1's name/admission number!
        r_mixed = client_a.post(
            "/api/v1/attendance/batch/",
            {
                "classId": str(self.class_a.id),
                "date": "2026-11-17",
                "studentStatusMap": {
                    str(self.student_a2.id): "Present",
                    str(self.student_b1.id): "Present",
                },
            },
            format="json",
        )
        self.assertEqual(r_mixed.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(AttendanceRecord.objects.filter(date="2026-11-17").exists())
        self.assertNotIn("SecretBeta", str(r_mixed.data))
        self.assertNotIn(self.student_b1.admission_number, str(r_mixed.data))

        # Batch on Teacher B's class -> 403
        r_cls_b = client_a.post(
            "/api/v1/attendance/batch/",
            {
                "classId": str(self.class_b.id),
                "date": "2026-11-18",
                "studentStatusMap": {str(self.student_b1.id): "Present"},
            },
            format="json",
        )
        self.assertEqual(r_cls_b.status_code, status.HTTP_403_FORBIDDEN)

    def test_examination_marks_historical_and_mixed_batch_protection(self):
        client_a = self._client_as(self.teacher_a_user)

        # Examination list & detail isolation
        r_exams = client_a.get("/api/v1/examinations/")
        self.assertEqual({r["id"] for r in self._rows(r_exams)}, {str(self.exam_a_quran.id)})
        self.assertEqual(client_a.get(f"/api/v1/examinations/{self.exam_a_arabic.id}/").status_code, status.HTTP_404_NOT_FOUND)
        self.assertEqual(client_a.get(f"/api/v1/examinations/{self.exam_b_fiqh.id}/").status_code, status.HTTP_404_NOT_FOUND)

        # Unassigned subject in own class -> 403
        r_unassigned_subj = client_a.post(
            "/api/v1/examinations/save-marks/",
            {
                "classId": str(self.class_a.id),
                "subjectId": str(self.subj_a_arabic.id),
                "examType": "Final",
                "academicYear": self.ay_current.name,
                "marks": {str(self.student_a1.id): 80},
            },
            format="json",
        )
        self.assertEqual(r_unassigned_subj.status_code, status.HTTP_403_FORBIDDEN)

        # Unassigned class -> 403
        r_unassigned_cls = client_a.post(
            "/api/v1/examinations/save-marks/",
            {
                "classId": str(self.class_b.id),
                "subjectId": str(self.subj_b_fiqh.id),
                "examType": "Final",
                "academicYear": self.ay_current.name,
                "marks": {str(self.student_b1.id): 80},
            },
            format="json",
        )
        self.assertEqual(r_unassigned_cls.status_code, status.HTTP_403_FORBIDDEN)

        # Unauthorized academic year on own class -> 403
        r_bad_ay = client_a.post(
            "/api/v1/examinations/save-marks/",
            {
                "classId": str(self.class_a.id),
                "subjectId": str(self.subj_a_quran.id),
                "examType": "Final",
                "academicYear": self.ay_old.name,
                "marks": {str(self.student_a1.id): 80},
            },
            format="json",
        )
        self.assertEqual(r_bad_ay.status_code, status.HTTP_403_FORBIDDEN)

        # Outside student inside authorized class/subject save-marks -> 400 and zero marks saved
        r_outside_stu = client_a.post(
            "/api/v1/examinations/save-marks/",
            {
                "classId": str(self.class_a.id),
                "subjectId": str(self.subj_a_quran.id),
                "examType": "Final",
                "academicYear": self.ay_current.name,
                "marks": {str(self.student_a1.id): 90, str(self.student_b1.id): 50},
            },
            format="json",
        )
        self.assertEqual(r_outside_stu.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertFalse(
            Examination.objects.filter(classroom=self.class_a, subject=self.subj_a_quran, exam_type="Final").exists()
        )

        # Mixed save-marks trying to clear existing historical mark for student_a2 while saving student_a1:
        # Must fail atomically (400), preserve mark_a2, and NOT commit student_a1's mark!
        r_clear = client_a.post(
            "/api/v1/examinations/save-marks/",
            {
                "classId": str(self.class_a.id),
                "subjectId": str(self.subj_a_quran.id),
                "examType": "Midterm",
                "academicYear": self.ay_current.name,
                "marks": {
                    str(self.student_a1.id): 95,
                    str(self.student_a2.id): "",
                },
            },
            format="json",
        )
        self.assertEqual(r_clear.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(ExaminationMark.objects.filter(pk=self.mark_a2.pk).exists())
        self.assertFalse(
            ExaminationMark.objects.filter(examination=self.exam_a_quran, student=self.student_a1).exists()
        )

        # Historical marks endpoint: ONLY authorized subject/class marks; query params cannot bypass scope
        r_hist = client_a.get("/api/v1/examinations/historical/")
        self.assertEqual(r_hist.status_code, status.HTTP_200_OK)
        self.assertEqual({m["id"] for m in r_hist.data}, {str(self.mark_a2.id)})
        self.assertEqual(client_a.get(f"/api/v1/examinations/historical/?student_id={self.student_b1.id}").data, [])
        self.assertEqual(
            client_a.get(f"/api/v1/examinations/historical/?student_id={self.student_b1.admission_number}").data, []
        )
        self.assertEqual(client_a.get(f"/api/v1/examinations/historical/?subject_id={self.subj_a_arabic.id}").data, [])
        self.assertEqual(client_a.get(f"/api/v1/examinations/historical/?class_id={self.class_b.id}").data, [])

    def test_dashboard_metrics_isolation_and_financial_denial(self):
        client_a = self._client_as(self.teacher_a_user)

        r_dash = client_a.get("/api/v1/dashboard/metrics/")
        self.assertEqual(r_dash.status_code, status.HTTP_200_OK)
        self.assertEqual(r_dash.data["totalClasses"], 1)
        self.assertEqual(r_dash.data["totalStudents"], 2)
        self.assertEqual(r_dash.data["totalSubjects"], 1)
        self.assertEqual(r_dash.data["totalTeachers"], 1)
        for fin_key in ("monthlyFeesCollected", "outstandingFees", "otherIncome", "totalExpenses", "netBalance"):
            self.assertNotIn(fin_key, r_dash.data)

        # Passing Teacher B's class_id returns 0 (never expands scope)
        r_other = client_a.get(f"/api/v1/dashboard/metrics/?class_id={self.class_b.id}")
        self.assertEqual(r_other.status_code, status.HTTP_200_OK)
        self.assertEqual(r_other.data["totalClasses"], 0)
        self.assertEqual(r_other.data["totalStudents"], 0)

        # Financial endpoints strictly denied
        for path in ("/api/v1/finances/overview/", "/api/v1/finances/invoices/", "/api/v1/payments/transactions/"):
            self.assertEqual(client_a.get(path).status_code, status.HTTP_403_FORBIDDEN)

    def test_missing_inactive_and_unassigned_teacher_profiles_fail_closed(self):
        for label, user in (
            ("unassigned", self.teacher_unassigned_user),
            ("unlinked", self.teacher_unlinked_user),
            ("inactive_profile", self.teacher_inactive_user),
        ):
            c = self._client_as(user)
            for path in (
                "/api/v1/students/",
                "/api/v1/classes/",
                "/api/v1/subjects/",
                "/api/v1/attendance/",
                "/api/v1/examinations/",
            ):
                resp = c.get(path)
                self.assertEqual(resp.status_code, status.HTTP_200_OK, f"{label} on {path}")
                self.assertEqual(self._rows(resp), [], f"{label} must see zero rows on {path}")

            self.assertEqual(c.get("/api/v1/examinations/historical/").data, [], f"{label} historical must be empty")

            dash = c.get("/api/v1/dashboard/metrics/").data
            self.assertEqual(dash["totalClasses"], 0, f"{label} dashboard totalClasses")
            self.assertEqual(dash["totalStudents"], 0, f"{label} dashboard totalStudents")
            self.assertEqual(dash["totalSubjects"], 0, f"{label} dashboard totalSubjects")

            # Write operations fail closed with 403
            self.assertEqual(
                c.post(
                    "/api/v1/attendance/batch/",
                    {
                        "classId": str(self.class_a.id),
                        "date": "2026-11-20",
                        "studentStatusMap": {str(self.student_a1.id): "Present"},
                    },
                    format="json",
                ).status_code,
                status.HTTP_403_FORBIDDEN,
                f"{label} attendance write must be 403",
            )
            self.assertEqual(
                c.post(
                    "/api/v1/examinations/save-marks/",
                    {
                        "classId": str(self.class_a.id),
                        "subjectId": str(self.subj_a_quran.id),
                        "examType": "Final",
                        "academicYear": self.ay_current.name,
                        "marks": {str(self.student_a1.id): 85},
                    },
                    format="json",
                ).status_code,
                status.HTTP_403_FORBIDDEN,
                f"{label} marks write must be 403",
            )

    def test_admin_regression_preserves_full_and_granular_permissions(self):
        # Full ADMIN sees all classrooms, subjects, teachers, students (with parent_phone), attendance & exams
        c_admin = self._client_as(self.admin_full)
        students = self._rows(c_admin.get("/api/v1/students/"))
        self.assertEqual(len(students), 4)
        self.assertTrue(all("parent_phone" in s and "parentPhone" in s for s in students))
        self.assertEqual(len(self._rows(c_admin.get("/api/v1/classes/"))), 3)
        self.assertEqual(len(self._rows(c_admin.get("/api/v1/subjects/"))), 4)
        self.assertEqual(len(self._rows(c_admin.get("/api/v1/teachers/"))), 4)
        self.assertEqual(len(self._rows(c_admin.get("/api/v1/attendance/"))), 2)
        self.assertEqual(len(self._rows(c_admin.get("/api/v1/examinations/"))), 3)
        self.assertEqual(c_admin.get("/api/v1/students/next-id/").status_code, status.HTTP_200_OK)

        # Unprovisioned ADMIN (no module permissions) is denied across all academic endpoints
        c_unprov = self._client_as(self.admin_unprov)
        for path in (
            "/api/v1/students/",
            "/api/v1/classes/",
            "/api/v1/subjects/",
            "/api/v1/teachers/",
            "/api/v1/attendance/",
            "/api/v1/examinations/",
        ):
            self.assertEqual(c_unprov.get(path).status_code, status.HTTP_403_FORBIDDEN, f"Expected 403 on {path}")
