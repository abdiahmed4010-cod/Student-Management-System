"""
Tests for Teacher User Account Creation, 1-to-1 Uniqueness, Default Permissions,
and End-to-End Authentication Lifecycle.
"""

from datetime import date
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from apps.academics.models import Classroom, Teacher
from apps.accounts.models import TEACHER_FORBIDDEN_MODULES, UserPermission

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
class TeacherAccountAndAuthLifecycleTests(APITestCase):
    def setUp(self):
        self.admin = User.objects.create_superuser(
            email="admin.lifecycle@alimaama.test",
            password="StrongAdminPassword!2026",
            full_name="Lifecycle Admin",
        )
        self.teacher_one = Teacher.objects.create(
            full_name="Ustadh Hassan Omar",
            email="hassan.omar@alimaama.test",
            phone="063-1112233",
            specialization="Fiqh",
            joined_date=date(2026, 9, 1),
        )
        self.teacher_two = Teacher.objects.create(
            full_name="Ustadha Halima Farah",
            email="halima.farah@alimaama.test",
            phone="063-4445566",
            specialization="Arabic",
            joined_date=date(2026, 9, 1),
        )
        self.classroom = Classroom.objects.create(
            name="Grade 4",
            section="A",
            academic_year="2026-2027",
            teacher=self.teacher_one,
        )

    def _auth_as(self, user):
        self.client.force_authenticate(user=user)

    def test_create_teacher_user_persists_hashes_and_provisions_permissions(self):
        self._auth_as(self.admin)
        payload = {
            "full_name": "Ustadh Hassan Omar",
            "email": "Hassan.Login@Alimaama.Test",
            "role": "TEACHER",
            "status": "Active",
            "teacher": str(self.teacher_one.id),
            "password": "TeacherLogin!2026",
        }
        res = self.client.post("/api/v1/users/", payload, format="json")
        self.assertEqual(res.status_code, status.HTTP_201_CREATED, res.data)
        self.assertNotIn("password", res.data)
        self.assertEqual(res.data["email"], "hassan.login@alimaama.test")
        self.assertEqual(res.data["role"], "TEACHER")
        self.assertEqual(str(res.data["teacher"]), str(self.teacher_one.id))

        user = User.objects.get(id=res.data["id"])
        self.assertTrue(user.check_password("TeacherLogin!2026"))
        self.assertNotEqual(user.password, "TeacherLogin!2026")
        self.assertEqual(self.teacher_one.user_account, user)

        # Verify teacher_default permissions provisioned without duplicates
        perms = UserPermission.objects.filter(user=user)
        self.assertEqual(perms.count(), 7)
        self.assertFalse(perms.filter(module__in=TEACHER_FORBIDDEN_MODULES).exists())
        self.assertTrue(user.has_perm("students.can_view"))
        self.assertTrue(user.has_perm("attendance.can_add"))
        self.assertFalse(user.has_perm("payments.can_view"))
        self.assertFalse(user.has_perm("users.can_view"))

        # Verify teacher can log in via /api/v1/auth/token/
        self.client.force_authenticate(user=None)
        login_res = self.client.post(
            "/api/v1/auth/token/",
            {"email": "hassan.login@alimaama.test", "password": "TeacherLogin!2026"},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_200_OK, login_res.data)
        self.assertIn("access", login_res.data)
        self.assertEqual(login_res.data["user"]["role"], "TEACHER")
        self.assertEqual(login_res.data["user"]["teacherId"], str(self.teacher_one.id))

        access_token = login_res.data["access"]
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {access_token}")

        # Verify /api/v1/auth/me/
        me_res = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me_res.status_code, status.HTTP_200_OK)
        self.assertEqual(me_res.data["role"], "TEACHER")
        self.assertEqual(me_res.data["teacherId"], str(self.teacher_one.id))
        self.assertTrue(me_res.data["effective_permissions"]["attendance"]["view"])
        self.assertFalse(me_res.data["effective_permissions"]["payments"]["view"])

        # Verify scoped dashboard & academic access
        self.assertEqual(self.client.get("/api/v1/dashboard/metrics/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/students/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/attendance/").status_code, status.HTTP_200_OK)

        # Verify ADMIN-only and financial endpoints are denied (403)
        self.assertEqual(self.client.get("/api/v1/users/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/v1/finances/payments/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/v1/finances/fee-structures/").status_code, status.HTTP_403_FORBIDDEN)

    def test_duplicate_teacher_user_account_rejected_by_serializer_and_db(self):
        self._auth_as(self.admin)
        first = self.client.post(
            "/api/v1/users/",
            {
                "full_name": "Ustadh Hassan Omar",
                "email": "hassan.one@alimaama.test",
                "role": "TEACHER",
                "teacher": str(self.teacher_one.id),
                "password": "TeacherLogin!2026",
            },
            format="json",
        )
        self.assertEqual(first.status_code, status.HTTP_201_CREATED)

        second = self.client.post(
            "/api/v1/users/",
            {
                "full_name": "Ustadh Hassan Duplicate",
                "email": "hassan.two@alimaama.test",
                "role": "TEACHER",
                "teacher": str(self.teacher_one.id),
                "password": "TeacherLogin!2026",
            },
            format="json",
        )
        self.assertEqual(second.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertIn("teacherId", second.data)

        # DB-level OneToOne uniqueness guard
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                User.objects.create_user(
                    email="hassan.dbdup@alimaama.test",
                    password="TeacherLogin!2026",
                    full_name="DB Duplicate",
                    role="TEACHER",
                    teacher=self.teacher_one,
                )

    def test_admin_role_cannot_link_teacher_and_unlinked_users_allowed(self):
        self._auth_as(self.admin)
        res = self.client.post(
            "/api/v1/users/",
            {
                "full_name": "Admin With Teacher",
                "email": "admin.teacher@alimaama.test",
                "role": "ADMIN",
                "teacher": str(self.teacher_one.id),
                "password": "AdminLogin!2026",
            },
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_400_BAD_REQUEST)

        # Unlinked ADMIN and unlinked TEACHER accounts are allowed
        unlinked_admin = self.client.post(
            "/api/v1/users/",
            {
                "full_name": "Unlinked Admin",
                "email": "unlinked.admin@alimaama.test",
                "role": "ADMIN",
                "teacher": None,
                "password": "AdminLogin!2026",
            },
            format="json",
        )
        self.assertEqual(unlinked_admin.status_code, status.HTTP_201_CREATED)

        unlinked_teacher = self.client.post(
            "/api/v1/users/",
            {
                "full_name": "Unlinked Teacher",
                "email": "unlinked.teacher@alimaama.test",
                "role": "TEACHER",
                "teacher": None,
                "password": "TeacherLogin!2026",
            },
            format="json",
        )
        self.assertEqual(unlinked_teacher.status_code, status.HTTP_201_CREATED)

    def test_update_preserves_own_teacher_and_deactivated_cannot_login(self):
        self._auth_as(self.admin)
        u1 = self.client.post(
            "/api/v1/users/",
            {
                "full_name": "Ustadh Hassan Omar",
                "email": "hassan.upd@alimaama.test",
                "role": "TEACHER",
                "teacher": str(self.teacher_one.id),
                "password": "TeacherLogin!2026",
            },
            format="json",
        ).data
        u2 = self.client.post(
            "/api/v1/users/",
            {
                "full_name": "Ustadha Halima Farah",
                "email": "halima.upd@alimaama.test",
                "role": "TEACHER",
                "teacher": str(self.teacher_two.id),
                "password": "TeacherLogin!2026",
            },
            format="json",
        ).data

        # Updating u1 with its own teacher succeeds
        upd_ok = self.client.patch(
            f"/api/v1/users/{u1['id']}/",
            {"full_name": "Ustadh Hassan Updated", "teacherId": str(self.teacher_one.id)},
            format="json",
        )
        self.assertEqual(upd_ok.status_code, status.HTTP_200_OK)
        self.assertEqual(str(upd_ok.data["teacher"]), str(self.teacher_one.id))

        # Reassigning u1 to teacher_two (already linked to u2) fails with 400
        upd_dup = self.client.patch(
            f"/api/v1/users/{u1['id']}/",
            {"teacherId": str(self.teacher_two.id)},
            format="json",
        )
        self.assertEqual(upd_dup.status_code, status.HTTP_400_BAD_REQUEST)

        # Deactivating u1 syncs is_active=False and blocks login
        deact = self.client.patch(
            f"/api/v1/users/{u1['id']}/",
            {"status": "Deactivated"},
            format="json",
        )
        self.assertEqual(deact.status_code, status.HTTP_200_OK)
        self.assertFalse(deact.data["is_active"])

        self.client.force_authenticate(user=None)
        login_res = self.client.post(
            "/api/v1/auth/token/",
            {"email": "hassan.upd@alimaama.test", "password": "TeacherLogin!2026"},
            format="json",
        )
        self.assertEqual(login_res.status_code, status.HTTP_401_UNAUTHORIZED)

        # Existing ADMIN login still works
        admin_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": "admin.lifecycle@alimaama.test", "password": "StrongAdminPassword!2026"},
            format="json",
        )
        self.assertEqual(admin_login.status_code, status.HTTP_200_OK)
