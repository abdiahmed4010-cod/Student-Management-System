"""
Automated model, FK, on_delete, unique, and CHECK constraint tests for apps.academics
and the deferred accounts.User.teacher relationship.
"""

import datetime
import uuid

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.models import RestrictedError
from django.test import TestCase

from apps.academics.models import (
    Classroom,
    Subject,
    Teacher,
    TeacherClassAssignment,
    TeacherSubjectAssignment,
)

User = get_user_model()


class AcademicsModelsTests(TestCase):
    def setUp(self):
        self.teacher = Teacher.objects.create(
            full_name="Ustadh Ahmed Ali",
            email="ahmed.ali@studently.edu",
            phone="063-4001122",
            specialization="Islamic Studies",
            joined_date=datetime.date(2024, 9, 1),
        )
        self.classroom = Classroom.objects.create(
            name="Grade 1",
            section="A",
            room="Room 101",
            capacity=35,
            academic_year="2026-2027",
            teacher=self.teacher,
        )
        self.subject = Subject.objects.create(
            classroom=self.classroom,
            name="Mathematics",
            code="MATH101",
            max_marks=100,
        )

    def test_uuid_primary_keys_and_user_teacher_relationship(self):
        self.assertIsInstance(self.teacher.id, uuid.UUID)
        self.assertIsInstance(self.classroom.id, uuid.UUID)
        self.assertIsInstance(self.subject.id, uuid.UUID)

        user = User.objects.create_user(
            email="teacher.login@studently.edu",
            password="Str0ng!TeacherPass#2026",
            full_name="Ustadh Ahmed Ali",
            role="TEACHER",
            teacher=self.teacher,
        )
        self.assertEqual(user.teacher_id, self.teacher.id)
        self.assertEqual(self.teacher.user_account, user)

        # Deleting Teacher sets User.teacher to NULL (ON DELETE SET NULL) and Classroom.teacher to NULL
        self.teacher.delete()
        user.refresh_from_db()
        self.classroom.refresh_from_db()
        self.assertIsNone(user.teacher)
        self.assertIsNone(self.classroom.teacher)

    def test_unique_constraints_and_junction_cascades(self):
        # Duplicate classroom (name, section, academic_year)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Classroom.objects.create(
                    name="Grade 1",
                    section="A",
                    academic_year="2026-2027",
                )

        # Duplicate subject code within same classroom
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Subject.objects.create(
                    classroom=self.classroom,
                    name="Math Duplicate",
                    code="MATH101",
                )

        # Duplicate TeacherClassAssignment & TeacherSubjectAssignment
        tca = TeacherClassAssignment.objects.create(
            teacher=self.teacher,
            classroom=self.classroom,
        )
        self.assertIsInstance(tca.id, uuid.UUID)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TeacherClassAssignment.objects.create(
                    teacher=self.teacher,
                    classroom=self.classroom,
                )

        tsa = TeacherSubjectAssignment.objects.create(
            teacher=self.teacher,
            subject=self.subject,
        )
        self.assertIsInstance(tsa.id, uuid.UUID)
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                TeacherSubjectAssignment.objects.create(
                    teacher=self.teacher,
                    subject=self.subject,
                )

        # Classroom deletion is RESTRICTED while Subject references it
        with self.assertRaises(RestrictedError):
            self.classroom.delete()

        # Deleting Teacher CASCADES to junction tables
        self.teacher.delete()
        self.assertEqual(TeacherClassAssignment.objects.count(), 0)
        self.assertEqual(TeacherSubjectAssignment.objects.count(), 0)

    def test_db_check_constraints(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                with connection.cursor() as cursor:
                    cursor.execute(
                        "UPDATE studently_teachers SET account_status = 'Fired' WHERE id = %s;",
                        [self.teacher.id.hex],
                    )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Classroom.objects.create(
                    name="Grade 2",
                    section="A",
                    capacity=0,
                    academic_year="2026-2027",
                )
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Subject.objects.create(
                    classroom=self.classroom,
                    name="Zero Marks",
                    code="ZERO01",
                    max_marks=0,
                )


class ClassroomAPITests(TestCase):
    def setUp(self):
        from rest_framework.test import APIClient
        self.client = APIClient()
        self.admin = User.objects.create_superuser(
            email="admin.classes@studently.edu",
            password="StrongPassword123!",
            full_name="Class Admin",
            role="ADMIN",
        )
        self.client.force_authenticate(user=self.admin)
        self.teacher = Teacher.objects.create(
            full_name="Teacher Omar",
            email="omar@studently.edu",
            phone="063-445566",
            joined_date=datetime.date(2025, 1, 1),
        )

    def test_create_class_with_camel_case_and_teacher_mapping(self):
        payload = {
            "name": "Grade 5",
            "section": "A",
            "room": "Room 501",
            "capacity": 30,
            "academicYear": "2026-2027",
            "teacherId": str(self.teacher.id),
        }
        res = self.client.post("/api/v1/classes/", payload, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertEqual(res.data["name"], "Grade 5")
        self.assertEqual(res.data["academicYear"], "2026-2027")
        self.assertEqual(res.data["teacherId"], str(self.teacher.id))

        # Verify in DB
        cls = Classroom.objects.get(name="Grade 5")
        self.assertEqual(cls.section, "A")
        self.assertEqual(cls.room, "Room 501")
        self.assertEqual(cls.capacity, 30)
        self.assertEqual(cls.academic_year, "2026-2027")
        self.assertEqual(cls.teacher, self.teacher)

    def test_update_class_with_patch(self):
        cls = Classroom.objects.create(
            name="Grade 6",
            section="A",
            room="Room 601",
            capacity=25,
            academic_year="2026-2027",
        )
        update_payload = {
            "name": "Grade 6 Updated",
            "room": "Room 602",
            "capacity": 35,
            "teacherId": str(self.teacher.id),
        }
        res = self.client.patch(f"/api/v1/classes/{cls.id}/", update_payload, format="json")
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.data["name"], "Grade 6 Updated")
        self.assertEqual(res.data["room"], "Room 602")
        self.assertEqual(res.data["capacity"], 35)
        self.assertEqual(res.data["teacherId"], str(self.teacher.id))

        cls.refresh_from_db()
        self.assertEqual(cls.name, "Grade 6 Updated")
        self.assertEqual(cls.room, "Room 602")
        self.assertEqual(cls.capacity, 35)
        self.assertEqual(cls.teacher, self.teacher)

    def test_create_class_unassigned_teacher_empty_string(self):
        payload = {
            "name": "Grade 7",
            "section": "A",
            "room": "Room 701",
            "capacity": 20,
            "academicYear": "2026-2027",
            "teacherId": "",
        }
        res = self.client.post("/api/v1/classes/", payload, format="json")
        self.assertEqual(res.status_code, 201)
        self.assertIsNone(res.data["teacherId"])

        cls = Classroom.objects.get(name="Grade 7")
        self.assertIsNone(cls.teacher)

    def test_create_class_duplicate_unique_constraint_fails(self):
        Classroom.objects.create(
            name="Grade 8",
            section="A",
            academic_year="2026-2027",
        )
        payload = {
            "name": "Grade 8",
            "section": "A",
            "academicYear": "2026-2027",
        }
        res = self.client.post("/api/v1/classes/", payload, format="json")
        self.assertEqual(res.status_code, 400)
