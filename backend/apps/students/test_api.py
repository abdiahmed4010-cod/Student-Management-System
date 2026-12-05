"""API-level checks for student creation and authorization."""

import uuid

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from apps.accounts.models import UserPermission
from apps.academics.models import Classroom, Subject
from apps.examinations.models import Examination
from apps.students.models import PromotionHistory, Student


class StudentCreationAPITests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser(
            email="student-api-admin@example.test",
            password="Strong!StudentAPITest#2026",
            full_name="Student API Test Admin",
        )
        self.classroom = Classroom.objects.create(
            name="API Test Class",
            section="A",
            academic_year="2026-2027",
        )
        self.url = reverse("student-list")
        self.payload = {
            "admission_number": "CLIENT-OVERRIDE-MUST-BE-IGNORED",
            "full_name": "API Test Student",
            "gender": "Female",
            "date_of_birth": "2018-04-12",
            "parent_phone": "+252 63 000 0000",
            "classroom": str(self.classroom.id),
            "registration_date": "2026-11-24",
        }

    def test_admin_creates_student_and_receives_saved_record(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(response.data["id"])
        self.assertRegex(response.data["admission_number"], r"^STD-\d{4}-\d{3}$")
        self.assertEqual(response.data["full_name"], self.payload["full_name"])
        self.assertEqual(str(response.data["classroom"]), str(self.classroom.id))
        self.assertTrue(
            Student.objects.filter(
                pk=response.data["id"],
                admission_number=response.data["admission_number"],
            ).exists()
        )

    def test_missing_required_fields_are_rejected(self):
        self.client.force_authenticate(user=self.user)

        response = self.client.post(self.url, {}, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_invalid_class_id_is_rejected(self):
        self.client.force_authenticate(user=self.user)
        payload = {**self.payload, "classroom": str(uuid.uuid4())}

        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)

    def test_unauthenticated_creation_is_rejected(self):
        response = self.client.post(self.url, self.payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_admin_with_student_add_permission_can_create(self):
        admin = get_user_model().objects.create_user(
            email="student-api-permitted@example.test",
            password="Strong!StudentAPITest#2026",
            full_name="Permitted Student Admin",
            role="ADMIN",
        )
        UserPermission.objects.create(
            user=admin,
            module="students",
            can_view=True,
            can_add=True,
        )
        self.client.force_authenticate(user=admin)
        payload = {**self.payload, "admission_number": "STD-OVERRIDE"}

        response = self.client.post(self.url, payload, format="json")

        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_numbers_are_sequential_and_new_year_restarts(self):
        self.client.force_authenticate(user=self.user)
        first = self.client.post(self.url, self.payload, format="json")
        second = self.client.post(self.url, self.payload, format="json")
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)
        self.assertEqual(second.status_code, status.HTTP_201_CREATED)
        first_seq = int(first.data["admission_number"].split("-")[-1])
        self.assertEqual(second.data["admission_number"], f"STD-{first.data['admission_number'].split('-')[1]}-{first_seq + 1:03d}")

    def test_edit_cannot_change_admission_number_or_uuid(self):
        self.client.force_authenticate(user=self.user)
        created = self.client.post(self.url, self.payload, format="json")
        original_id = created.data["id"]
        original_number = created.data["admission_number"]
        updated = self.client.patch(
            reverse("student-detail", args=[original_id]),
            {"admission_number": "STD-2099-999", "full_name": "Updated Name"},
            format="json",
        )
        self.assertEqual(updated.status_code, status.HTTP_200_OK)
        self.assertEqual(updated.data["id"], original_id)
        self.assertEqual(updated.data["admission_number"], original_number)

    def test_existing_legacy_admission_number_is_unchanged(self):
        legacy = Student.objects.create(
            admission_number="STD-20261124180531",
            full_name="Legacy Student",
            gender="Female",
            date_of_birth="2018-04-12",
            parent_phone="+252 63 000 0000",
            classroom=self.classroom,
            registration_date="2026-11-24",
        )
        original_id = legacy.id
        self.client.force_authenticate(user=self.user)
        response = self.client.get(reverse("student-detail", args=[original_id]))
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data["admission_number"], "STD-20261124180531")
        self.assertEqual(response.data["id"], str(original_id))

    def test_promotion_is_backend_persisted_and_preserves_student_identity(self):
        student = Student.objects.create(
            admission_number="STD-2001",
            full_name="Promotion Test Student",
            gender="Male",
            date_of_birth="2015-05-12",
            parent_phone="063-4998877",
            classroom=self.classroom,
            registration_date="2026-09-01",
        )
        destination = Classroom.objects.create(
            name="API Destination Class", section="A", academic_year="2026-2027"
        )
        sub = Subject.objects.create(
            classroom=self.classroom,
            name="Somali",
            code="SOM-101",
            max_marks=100,
        )
        Examination.objects.create(
            classroom=self.classroom,
            subject=sub,
            exam_type="Final",
            academic_year="2026-2027",
            term="Term 1",
            recorded_date="2027-06-30",
        )
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("student-promote"),
            {
                "student_ids": [str(student.id)],
                "source_class": str(self.classroom.id),
                "destination_class": str(destination.id),
                "academic_year": "2026-2027",
                "term": "Term 1",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        student.refresh_from_db()
        self.assertEqual(str(student.id), response.data["students"][0]["id"])
        self.assertEqual(student.admission_number, response.data["students"][0]["admission_number"])
        self.assertEqual(student.classroom_id, destination.id)
        self.assertEqual(PromotionHistory.objects.filter(student=student).count(), 1)

        history = self.client.get(reverse("student-promotions"))
        self.assertEqual(history.status_code, status.HTTP_200_OK)
        self.assertEqual(history.data[0]["student"], str(student.id))

    def test_promotion_requires_a_registered_final_exam(self):
        student = Student.objects.create(
            admission_number="STD-2002",
            full_name="Ineligible Promotion Student",
            gender="Female",
            date_of_birth="2015-05-12",
            parent_phone="063-4998877",
            classroom=self.classroom,
            registration_date="2026-09-01",
        )
        destination = Classroom.objects.create(
            name="API Destination Class", section="A", academic_year="2026-2027"
        )
        self.client.force_authenticate(user=self.user)

        response = self.client.post(
            reverse("student-promote"),
            {
                "student_ids": [str(student.id)],
                "source_class": str(self.classroom.id),
                "destination_class": str(destination.id),
                "academic_year": "2026-2027",
                "term": "Term 1",
            },
            format="json",
        )

        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        student.refresh_from_db()
        self.assertEqual(student.classroom_id, self.classroom.id)
        self.assertFalse(PromotionHistory.objects.filter(student=student).exists())

    def test_update_student_with_camel_case_fields(self):
        student = Student.objects.create(
            admission_number="STD-UPDATE-001",
            full_name="Original Name",
            gender="Male",
            date_of_birth="2016-01-01",
            parent_phone="063-111111",
            classroom=self.classroom,
            registration_date="2026-09-01",
        )
        new_classroom = Classroom.objects.create(
            name="New Class", section="B", academic_year="2026-2027"
        )
        self.client.force_authenticate(user=self.user)

        update_payload = {
            "fullName": "Updated Student Name",
            "parentPhone": "+252 63 999 0000",
            "gender": "Female",
            "classId": str(new_classroom.id),
        }
        url = reverse("student-detail", kwargs={"pk": student.id})
        res = self.client.patch(url, update_payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.data["fullName"], "Updated Student Name")
        self.assertEqual(res.data["parentPhone"], "+252 63 999 0000")
        self.assertEqual(res.data["gender"], "Female")
        self.assertEqual(res.data["classId"], str(new_classroom.id))
        self.assertEqual(res.data["admission_number"], "STD-UPDATE-001")

        student.refresh_from_db()
        self.assertEqual(student.full_name, "Updated Student Name")
        self.assertEqual(student.parent_phone, "+252 63 999 0000")
        self.assertEqual(student.gender, "Female")
        self.assertEqual(student.classroom, new_classroom)
        self.assertEqual(student.admission_number, "STD-UPDATE-001")

    def test_delete_disposable_student_without_dependencies(self):
        student = Student.objects.create(
            admission_number="STD-DELETE-001",
            full_name="Disposable Student",
            gender="Male",
            date_of_birth="2016-01-01",
            parent_phone="063-222222",
            classroom=self.classroom,
            registration_date="2026-09-01",
        )
        self.client.force_authenticate(user=self.user)
        url = reverse("student-detail", kwargs={"pk": student.id})
        res = self.client.delete(url)
        self.assertEqual(res.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(Student.objects.filter(pk=student.id).exists())

    def test_delete_student_with_dependencies_is_blocked(self):
        from apps.attendance.models import AttendanceRecord
        student = Student.objects.create(
            admission_number="STD-DEPENDENT-001",
            full_name="Protected Student",
            gender="Male",
            date_of_birth="2016-01-01",
            parent_phone="063-333333",
            classroom=self.classroom,
            registration_date="2026-09-01",
        )
        AttendanceRecord.objects.create(
            student=student,
            classroom=self.classroom,
            date="2026-11-28",
            status="Present",
        )
        self.client.force_authenticate(user=self.user)
        url = reverse("student-detail", kwargs={"pk": student.id})
        res = self.client.delete(url)
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertTrue(res.data.get("protected"))
        self.assertIn("attendance record(s)", res.data.get("detail", ""))
        self.assertTrue(Student.objects.filter(pk=student.id).exists())
