"""
Phase 1 Critical Remediation Regression Test Suite (DEP-02, DEP-03, DEP-05).

Verifies:
- DEP-02: CanManageUsers enforces users.can_edit for apply_profile and fails closed
          on unrecognized actions while preserving SUPER_ADMIN and authorized admin access.
- DEP-03: ExaminationViewSet / ExaminationSerializer enforce teacher classroom and subject
          boundaries on POST/PATCH/PUT, and check_object_boundary() fails closed for
          unsupported models with explicit rules for all teacher-accessible models.
- DEP-05: Authenticated POST /api/v1/auth/change-password/ verifies current password,
          validates new password strength, rejects invalid/inactive requests, and updates hash.
"""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

from django.conf import settings as django_settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import override_settings
from rest_framework import status
from rest_framework.test import APITestCase

from apps.academics.models import (
    Classroom,
    Subject,
    Teacher,
    TeacherClassAssignment,
    TeacherSubjectAssignment,
)
from apps.accounts.models import UserPermission
from apps.accounts.permissions import CanManageUsers
from apps.accounts.rbac import check_object_boundary, provision_user_permissions
from apps.attendance.models import AttendanceRecord
from apps.core.models import SystemSetting
from apps.examinations.models import Examination, ExaminationMark
from apps.finances.models import Expense, Income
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
            "auth_change_password": "1000/min",
        },
    }
)
class Phase1CriticalRemediationTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.superadmin = User.objects.create_superuser(
            email="super.phase1@alimaama.test",
            password="SuperStrongPassword!2026",
            full_name="Super Admin Phase1",
            role="ADMIN",
        )
        self.view_only_admin = User.objects.create_user(
            email="viewer.phase1@alimaama.test",
            password="ViewerStrongPassword!2026",
            full_name="View Only Admin",
            role="ADMIN",
        )
        UserPermission.objects.create(
            user=self.view_only_admin,
            module="users",
            can_view=True,
            can_add=False,
            can_edit=False,
            can_delete=False,
        )

        self.edit_admin = User.objects.create_user(
            email="editor.phase1@alimaama.test",
            password="EditorStrongPassword!2026",
            full_name="Authorized User Admin",
            role="ADMIN",
        )
        UserPermission.objects.create(
            user=self.edit_admin,
            module="users",
            can_view=True,
            can_add=True,
            can_edit=True,
            can_delete=False,
        )
        UserPermission.objects.create(
            user=self.edit_admin,
            module="examinations",
            can_view=True,
            can_add=True,
            can_edit=True,
            can_delete=False,
        )

        self.target_admin = User.objects.create_user(
            email="target.phase1@alimaama.test",
            password="TargetStrongPassword!2026",
            full_name="Target Staff Account",
            role="ADMIN",
        )

        # Teachers, Classrooms, Subjects, Students
        self.teacher_one = Teacher.objects.create(
            full_name="Ustadh Bilal",
            email="bilal.phase1@alimaama.test",
            phone="063-4110001",
            specialization="Quran",
            joined_date=date(2026, 9, 1),
        )
        self.user_teacher_one = User.objects.create_user(
            email=self.teacher_one.email,
            password="TeacherOnePassword!2026",
            full_name=self.teacher_one.full_name,
            role="TEACHER",
            teacher=self.teacher_one,
        )
        provision_user_permissions(self.user_teacher_one, "teacher_default")

        self.teacher_two = Teacher.objects.create(
            full_name="Ustadha Maryam",
            email="maryam.phase1@alimaama.test",
            phone="063-4110002",
            specialization="Fiqh",
            joined_date=date(2026, 9, 1),
        )
        self.user_teacher_two = User.objects.create_user(
            email=self.teacher_two.email,
            password="TeacherTwoPassword!2026",
            full_name=self.teacher_two.full_name,
            role="TEACHER",
            teacher=self.teacher_two,
        )
        provision_user_permissions(self.user_teacher_two, "teacher_default")

        self.class_assigned = Classroom.objects.create(
            name="Grade 1",
            section="A",
            academic_year="2026-2027",
            teacher=self.teacher_one,
        )
        TeacherClassAssignment.objects.create(
            teacher=self.teacher_one,
            classroom=self.class_assigned,
        )

        self.class_unassigned = Classroom.objects.create(
            name="Grade 2",
            section="A",
            academic_year="2026-2027",
            teacher=self.teacher_two,
        )
        TeacherClassAssignment.objects.create(
            teacher=self.teacher_two,
            classroom=self.class_unassigned,
        )

        self.subject_assigned = Subject.objects.create(
            classroom=self.class_assigned,
            name="Quran",
            code="QUR-101",
            max_marks=100,
        )
        self.subject_unassigned_same_class = Subject.objects.create(
            classroom=self.class_assigned,
            name="Arabic",
            code="ARB-101",
            max_marks=100,
        )
        self.subject_other_class = Subject.objects.create(
            classroom=self.class_unassigned,
            name="Fiqh",
            code="FIQ-201",
            max_marks=100,
        )
        TeacherSubjectAssignment.objects.create(
            teacher=self.teacher_one,
            subject=self.subject_assigned,
        )
        TeacherSubjectAssignment.objects.create(
            teacher=self.teacher_two,
            subject=self.subject_other_class,
        )

        self.student_assigned = Student.objects.create(
            admission_number="STD-2026-501",
            full_name="Yusuf Ahmed",
            gender="Male",
            date_of_birth=date(2017, 5, 1),
            parent_phone="063-4110011",
            classroom=self.class_assigned,
            registration_date=date(2026, 9, 1),
        )
        self.student_unassigned = Student.objects.create(
            admission_number="STD-2026-502",
            full_name="Sahra Ali",
            gender="Female",
            date_of_birth=date(2016, 4, 2),
            parent_phone="063-4110012",
            classroom=self.class_unassigned,
            registration_date=date(2026, 9, 1),
        )

    def tearDown(self):
        cache.clear()

    # =========================================================================
    # DEP-02: CanManageUsers RBAC Tests
    # =========================================================================

    def test_dep02_view_only_admin_cannot_apply_profile(self):
        """Admin with only users.can_view must receive 403 on apply-profile."""
        self.client.force_authenticate(user=self.view_only_admin)
        for profile in ("bursar", "academic_registrar"):
            response = self.client.post(
                f"/api/v1/users/{self.target_admin.id}/apply-profile/",
                {"profile": profile},
                format="json",
            )
            self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.target_admin.module_permissions.count(), 0)

    def test_dep02_unknown_action_fails_closed(self):
        """CanManageUsers must fail closed for unrecognized or unmapped actions."""
        perm = CanManageUsers()
        for method in ("POST", "PUT", "PATCH", "DELETE", "GET"):
            fake_request = SimpleNamespace(user=self.view_only_admin, method=method)
            fake_view = SimpleNamespace(action="unrecognized_custom_action")
            self.assertFalse(perm.has_permission(fake_request, fake_view))

        # Unmapped None action also fails closed
        fake_request = SimpleNamespace(user=self.edit_admin, method="POST")
        fake_view = SimpleNamespace(action=None)
        self.assertFalse(perm.has_permission(fake_request, fake_view))

    def test_dep02_authorized_edit_admin_can_apply_non_full_admin_profile(self):
        """Admin with users.can_edit retains legitimate apply-profile access (except full_admin)."""
        self.client.force_authenticate(user=self.edit_admin)
        ok_resp = self.client.post(
            f"/api/v1/users/{self.target_admin.id}/apply-profile/",
            {"profile": "bursar"},
            format="json",
        )
        self.assertEqual(ok_resp.status_code, status.HTTP_200_OK)
        self.assertTrue(self.target_admin.has_perm("payments.can_view"))

        # Still blocked from escalating to full_admin
        blocked_resp = self.client.post(
            f"/api/v1/users/{self.target_admin.id}/apply-profile/",
            {"profile": "full_admin"},
            format="json",
        )
        self.assertEqual(blocked_resp.status_code, status.HTTP_403_FORBIDDEN)

    def test_dep02_superadmin_retains_full_apply_profile_access(self):
        """Superuser retains full access including applying full_admin profile."""
        self.client.force_authenticate(user=self.superadmin)
        response = self.client.post(
            f"/api/v1/users/{self.target_admin.id}/apply-profile/",
            {"profile": "full_admin"},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(self.target_admin.has_perm("users.can_delete"))

    # =========================================================================
    # DEP-03: Examination Teacher Boundary & Fail-Closed Object Boundary Tests
    # =========================================================================

    def test_dep03_teacher_cannot_create_exam_for_unassigned_classroom(self):
        """POST /api/v1/examinations/ by teacher for unassigned classroom must return 403."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/examinations/",
            {
                "classroom": str(self.class_unassigned.id),
                "subject": str(self.subject_other_class.id),
                "exam_type": "Midterm",
                "academic_year": "2026-2027",
                "recorded_date": "2026-11-15",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(
            Examination.objects.filter(classroom=self.class_unassigned).exists()
        )

    def test_dep03_teacher_cannot_create_exam_for_unassigned_subject_in_assigned_class(self):
        """POST /api/v1/examinations/ by teacher for assigned class + unassigned subject must return 403."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/examinations/",
            {
                "classroom": str(self.class_assigned.id),
                "subject": str(self.subject_unassigned_same_class.id),
                "exam_type": "Midterm",
                "academic_year": "2026-2027",
                "recorded_date": "2026-11-15",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        self.assertFalse(
            Examination.objects.filter(subject=self.subject_unassigned_same_class).exists()
        )

    def test_dep03_teacher_can_create_exam_for_assigned_classroom_and_subject(self):
        """Authorized teacher creating an examination for assigned class & subject succeeds."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/examinations/",
            {
                "classroom": str(self.class_assigned.id),
                "subject": str(self.subject_assigned.id),
                "exam_type": "Midterm",
                "academic_year": "2026-2027",
                "recorded_date": "2026-11-15",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)
        self.assertTrue(
            Examination.objects.filter(
                classroom=self.class_assigned, subject=self.subject_assigned
            ).exists()
        )

    def test_dep03_teacher_cannot_reassign_exam_to_unassigned_subject_via_patch(self):
        """Teacher cannot PATCH an existing assigned exam to an unassigned subject."""
        exam = Examination.objects.create(
            classroom=self.class_assigned,
            subject=self.subject_assigned,
            exam_type="Final",
            academic_year="2026-2027",
            recorded_date=date(2026, 11, 20),
        )
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.patch(
            f"/api/v1/examinations/{exam.id}/",
            {"subject": str(self.subject_unassigned_same_class.id)},
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)
        exam.refresh_from_db()
        self.assertEqual(exam.subject_id, self.subject_assigned.id)

    def test_dep03_admin_can_create_exam_for_any_classroom_and_subject(self):
        """Authorized ADMIN retains legitimate examination creation across classrooms."""
        self.client.force_authenticate(user=self.edit_admin)
        response = self.client.post(
            "/api/v1/examinations/",
            {
                "classroom": str(self.class_unassigned.id),
                "subject": str(self.subject_other_class.id),
                "exam_type": "Final",
                "academic_year": "2026-2027",
                "recorded_date": "2026-11-25",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_dep03_check_object_boundary_explicit_rules_and_fail_closed(self):
        """check_object_boundary enforces explicit model rules and denies unsupported models."""
        att_assigned = AttendanceRecord.objects.create(
            student=self.student_assigned,
            classroom=self.class_assigned,
            teacher=self.teacher_one,
            date=date(2026, 11, 10),
            status="Present",
        )
        att_unassigned = AttendanceRecord.objects.create(
            student=self.student_unassigned,
            classroom=self.class_unassigned,
            teacher=self.teacher_two,
            date=date(2026, 11, 10),
            status="Present",
        )
        exam_assigned = Examination.objects.create(
            classroom=self.class_assigned,
            subject=self.subject_assigned,
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=date(2026, 11, 10),
        )
        exam_unassigned_subj = Examination.objects.create(
            classroom=self.class_assigned,
            subject=self.subject_unassigned_same_class,
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=date(2026, 11, 10),
        )
        mark_assigned = ExaminationMark.objects.create(
            examination=exam_assigned,
            student=self.student_assigned,
            subject=self.subject_assigned,
            score=Decimal("88.00"),
            recorded_by=self.teacher_one,
        )
        mark_unassigned = ExaminationMark.objects.create(
            examination=exam_unassigned_subj,
            student=self.student_assigned,
            subject=self.subject_unassigned_same_class,
            score=Decimal("75.00"),
        )

        # Positive boundaries
        self.assertTrue(check_object_boundary(self.user_teacher_one, "classes", "can_view", self.class_assigned))
        self.assertTrue(check_object_boundary(self.user_teacher_one, "subjects", "can_view", self.subject_assigned))
        self.assertTrue(check_object_boundary(self.user_teacher_one, "teachers", "can_view", self.teacher_one))
        self.assertTrue(check_object_boundary(self.user_teacher_one, "students", "can_view", self.student_assigned))
        self.assertTrue(check_object_boundary(self.user_teacher_one, "attendance", "can_view", att_assigned))
        self.assertTrue(check_object_boundary(self.user_teacher_one, "examinations", "can_view", exam_assigned))
        self.assertTrue(check_object_boundary(self.user_teacher_one, "examinations", "can_edit", mark_assigned))

        # Negative boundaries for teacher-accessible models
        self.assertFalse(check_object_boundary(self.user_teacher_one, "classes", "can_view", self.class_unassigned))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "subjects", "can_view", self.subject_unassigned_same_class))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "teachers", "can_view", self.teacher_two))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "students", "can_view", self.student_unassigned))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "attendance", "can_view", att_unassigned))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "examinations", "can_view", exam_unassigned_subj))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "examinations", "can_edit", mark_unassigned))

        # Fail closed on unsupported / sensitive models and arbitrary objects
        settings_obj, _ = SystemSetting.objects.get_or_create(pk=1)
        income_obj = Income.objects.create(
            title="Donation", category="Donations", amount=Decimal("100.00"),
            payment_method="Cash", date=date(2026, 11, 1), reference_number="INC-TEST-1",
        )
        expense_obj = Expense.objects.create(
            title="Power", category="Utilities", amount=Decimal("50.00"),
            payment_method="Cash", date=date(2026, 11, 1), reference_number="EXP-TEST-1",
        )
        self.assertFalse(check_object_boundary(self.user_teacher_one, "settings", "can_view", settings_obj))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "income", "can_view", income_obj))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "expenses", "can_view", expense_obj))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "users", "can_view", self.superadmin))
        self.assertFalse(check_object_boundary(self.user_teacher_one, "reports", "can_view", object()))

    # =========================================================================
    # DEP-05: Authenticated Change Password Tests
    # =========================================================================

    def test_dep05_change_password_requires_authentication(self):
        """Unauthenticated requests to /api/v1/auth/change-password/ return 401."""
        response = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "TeacherOnePassword!2026",
                "newPassword": "BrandNewPassword!2027",
                "confirmPassword": "BrandNewPassword!2027",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_dep05_change_password_rejects_wrong_current_password(self):
        """Incorrect current password is rejected with 400 and leaves password unchanged."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "WrongCurrentPassword!999",
                "newPassword": "BrandNewPassword!2027",
                "confirmPassword": "BrandNewPassword!2027",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_400_BAD_REQUEST)
        self.user_teacher_one.refresh_from_db()
        self.assertTrue(self.user_teacher_one.check_password("TeacherOnePassword!2026"))

    def test_dep05_change_password_validates_new_password_and_confirmation(self):
        """Weak password, mismatched confirmation, and identical password are all rejected."""
        self.client.force_authenticate(user=self.user_teacher_one)

        weak_resp = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "TeacherOnePassword!2026",
                "newPassword": "123",
                "confirmPassword": "123",
            },
            format="json",
        )
        self.assertEqual(weak_resp.status_code, status.HTTP_400_BAD_REQUEST)

        mismatch_resp = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "TeacherOnePassword!2026",
                "newPassword": "BrandNewPassword!2027",
                "confirmPassword": "DifferentPassword!2027",
            },
            format="json",
        )
        self.assertEqual(mismatch_resp.status_code, status.HTTP_400_BAD_REQUEST)

        same_resp = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "TeacherOnePassword!2026",
                "newPassword": "TeacherOnePassword!2026",
                "confirmPassword": "TeacherOnePassword!2026",
            },
            format="json",
        )
        self.assertEqual(same_resp.status_code, status.HTTP_400_BAD_REQUEST)

    def test_dep05_change_password_succeeds_and_updates_login_credentials(self):
        """Valid authenticated password change updates Django hash and token login."""
        self.client.force_authenticate(user=self.user_teacher_one)
        response = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "TeacherOnePassword!2026",
                "newPassword": "UpdatedTeacherPass!2027",
                "confirmPassword": "UpdatedTeacherPass!2027",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertTrue(response.data.get("success"))

        self.client.force_authenticate(user=None)
        old_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.user_teacher_one.email, "password": "TeacherOnePassword!2026"},
            format="json",
        )
        self.assertEqual(old_login.status_code, status.HTTP_401_UNAUTHORIZED)

        new_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.user_teacher_one.email, "password": "UpdatedTeacherPass!2027"},
            format="json",
        )
        self.assertEqual(new_login.status_code, status.HTTP_200_OK)
        self.assertIn("access", new_login.data)

    def test_dep05_deactivated_account_cannot_change_password(self):
        """Deactivated user cannot change password even with valid auth object."""
        self.target_admin.status = "Deactivated"
        self.target_admin.save(update_fields=["status"])
        self.client.force_authenticate(user=self.target_admin)
        response = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "TargetStrongPassword!2026",
                "newPassword": "NewTargetPassword!2027",
                "confirmPassword": "NewTargetPassword!2027",
            },
            format="json",
        )
        self.assertEqual(response.status_code, status.HTTP_403_FORBIDDEN)

    def test_dep05_change_password_revokes_old_refresh_tokens_and_preserves_other_users(self):
        """
        Password change blacklists all outstanding refresh tokens for the changing user,
        preserves unrelated users' refresh tokens, allows fresh login, and leaves
        previously issued stateless access tokens valid until normal expiry.
        """
        t1_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.user_teacher_one.email, "password": "TeacherOnePassword!2026"},
            format="json",
        )
        self.assertEqual(t1_login.status_code, status.HTTP_200_OK)
        t1_old_access = t1_login.data["access"]
        t1_old_refresh = t1_login.data["refresh"]

        t2_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.user_teacher_two.email, "password": "TeacherTwoPassword!2026"},
            format="json",
        )
        self.assertEqual(t2_login.status_code, status.HTTP_200_OK)
        t2_refresh = t2_login.data["refresh"]

        # Change teacher one's password using bearer authentication
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {t1_old_access}")
        change_resp = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "TeacherOnePassword!2026",
                "newPassword": "RevokedOldTokens!2027",
                "confirmPassword": "RevokedOldTokens!2027",
            },
            format="json",
        )
        self.assertEqual(change_resp.status_code, status.HTTP_200_OK)
        self.client.credentials()

        # Old refresh token for teacher one must be rejected (401)
        old_refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": t1_old_refresh},
            format="json",
        )
        self.assertEqual(old_refresh_resp.status_code, status.HTTP_401_UNAUTHORIZED)

        # Unrelated user's refresh token must remain valid (200)
        other_refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": t2_refresh},
            format="json",
        )
        self.assertEqual(other_refresh_resp.status_code, status.HTTP_200_OK)
        self.assertIn("access", other_refresh_resp.data)

        # Documented SimpleJWT behavior: stateless access token remains valid until normal expiry
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {t1_old_access}")
        access_check = self.client.get("/api/v1/auth/me/")
        self.assertEqual(access_check.status_code, status.HTTP_200_OK)
        self.client.credentials()

        # Fresh authentication with new password succeeds and issues working refresh token
        new_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.user_teacher_one.email, "password": "RevokedOldTokens!2027"},
            format="json",
        )
        self.assertEqual(new_login.status_code, status.HTTP_200_OK)
        new_refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": new_login.data["refresh"]},
            format="json",
        )
        self.assertEqual(new_refresh_resp.status_code, status.HTTP_200_OK)

    def test_dep05_failed_change_password_does_not_revoke_refresh_tokens(self):
        """A rejected password change must NOT revoke the user's existing refresh tokens."""
        login_resp = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.user_teacher_one.email, "password": "TeacherOnePassword!2026"},
            format="json",
        )
        self.assertEqual(login_resp.status_code, status.HTTP_200_OK)
        refresh_token = login_resp.data["refresh"]

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {login_resp.data['access']}")
        bad_resp = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "WrongPassword!999",
                "newPassword": "ShouldNotApply!2027",
                "confirmPassword": "ShouldNotApply!2027",
            },
            format="json",
        )
        self.assertEqual(bad_resp.status_code, status.HTTP_400_BAD_REQUEST)
        self.client.credentials()

        refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": refresh_token},
            format="json",
        )
        self.assertEqual(refresh_resp.status_code, status.HTTP_200_OK)

    def test_dep05_admin_reset_password_revokes_only_target_user_refresh_tokens(self):
        """Admin password reset blacklists target user's refresh tokens without affecting others."""
        target_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.target_admin.email, "password": "TargetStrongPassword!2026"},
            format="json",
        )
        self.assertEqual(target_login.status_code, status.HTTP_200_OK)
        target_refresh = target_login.data["refresh"]

        other_login = self.client.post(
            "/api/v1/auth/token/",
            {"email": self.user_teacher_two.email, "password": "TeacherTwoPassword!2026"},
            format="json",
        )
        self.assertEqual(other_login.status_code, status.HTTP_200_OK)
        other_refresh = other_login.data["refresh"]

        self.client.force_authenticate(user=self.superadmin)
        reset_resp = self.client.post(
            f"/api/v1/users/{self.target_admin.id}/reset-password/",
            {"newPassword": "AdminIssuedPass!2027"},
            format="json",
        )
        self.assertEqual(reset_resp.status_code, status.HTTP_200_OK)
        self.client.force_authenticate(user=None)

        # Target's old refresh token is revoked (401)
        target_refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": target_refresh},
            format="json",
        )
        self.assertEqual(target_refresh_resp.status_code, status.HTTP_401_UNAUTHORIZED)

        # Unrelated user's refresh token stays valid (200)
        other_refresh_resp = self.client.post(
            "/api/v1/auth/token/refresh/",
            {"refresh": other_refresh},
            format="json",
        )
        self.assertEqual(other_refresh_resp.status_code, status.HTTP_200_OK)

    # =========================================================================
    # DEP-03: Historical Examination Read Scope (Classroom AND Subject)
    # =========================================================================

    def test_dep03_historical_exam_scope_requires_both_classroom_and_subject(self):
        """
        GET /api/v1/examinations/historical/ must intersect classroom AND subject
        assignments for TEACHER users, blocking orphaned subject assignments and
        unassigned subjects while preserving ADMIN access.
        """
        exam_allowed = Examination.objects.create(
            classroom=self.class_assigned,
            subject=self.subject_assigned,
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=date(2026, 11, 1),
        )
        mark_allowed = ExaminationMark.objects.create(
            examination=exam_allowed,
            student=self.student_assigned,
            subject=self.subject_assigned,
            score=Decimal("91.00"),
            recorded_by=self.teacher_one,
        )

        # Assigned classroom, unassigned subject
        exam_unassigned_subject = Examination.objects.create(
            classroom=self.class_assigned,
            subject=self.subject_unassigned_same_class,
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=date(2026, 11, 1),
        )
        mark_unassigned_subject = ExaminationMark.objects.create(
            examination=exam_unassigned_subject,
            student=self.student_assigned,
            subject=self.subject_unassigned_same_class,
            score=Decimal("78.00"),
        )

        # Orphaned subject assignment: teacher_one assigned to subject_other_class
        # WITHOUT any TeacherClassAssignment / homeroom on class_unassigned
        TeacherSubjectAssignment.objects.create(
            teacher=self.teacher_one,
            subject=self.subject_other_class,
        )
        exam_orphaned_class = Examination.objects.create(
            classroom=self.class_unassigned,
            subject=self.subject_other_class,
            exam_type="Midterm",
            academic_year="2026-2027",
            recorded_date=date(2026, 11, 1),
        )
        mark_orphaned_class = ExaminationMark.objects.create(
            examination=exam_orphaned_class,
            student=self.student_unassigned,
            subject=self.subject_other_class,
            score=Decimal("84.00"),
            recorded_by=self.teacher_two,
        )

        # Teacher 1 sees ONLY mark_allowed (both classroom AND subject assigned)
        self.client.force_authenticate(user=self.user_teacher_one)
        teacher_resp = self.client.get("/api/v1/examinations/historical/")
        self.assertEqual(teacher_resp.status_code, status.HTTP_200_OK)
        returned_ids = {item["id"] for item in teacher_resp.data}
        self.assertEqual(returned_ids, {str(mark_allowed.id)})
        self.assertNotIn(str(mark_unassigned_subject.id), returned_ids)
        self.assertNotIn(str(mark_orphaned_class.id), returned_ids)

        # Admin sees all three historical marks
        self.client.force_authenticate(user=self.edit_admin)
        admin_resp = self.client.get("/api/v1/examinations/historical/")
        self.assertEqual(admin_resp.status_code, status.HTTP_200_OK)
        admin_ids = {item["id"] for item in admin_resp.data}
        self.assertEqual(
            admin_ids,
            {str(mark_allowed.id), str(mark_unassigned_subject.id), str(mark_orphaned_class.id)},
        )


class ChangePasswordThrottleTests(APITestCase):
    """Focused verification of scoped rate limiting on POST /api/v1/auth/change-password/."""

    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user(
            email="throttle.user@alimaama.test",
            password="InitialThrottlePass!2026",
            full_name="Throttle Test User",
            role="TEACHER",
        )

    def tearDown(self):
        cache.clear()

    def test_dep05_default_change_password_throttle_rate_configured(self):
        """Production settings register auth_change_password scoped throttle at 5/min."""
        from rest_framework.throttling import ScopedRateThrottle
        from apps.accounts.views import ChangePasswordView

        rates = django_settings.REST_FRAMEWORK.get("DEFAULT_THROTTLE_RATES", {})
        self.assertEqual(rates.get("auth_change_password"), "5/min")
        self.assertEqual(ChangePasswordView.throttle_classes, [ScopedRateThrottle])
        self.assertEqual(ChangePasswordView.throttle_scope, "auth_change_password")

    def test_dep05_change_password_throttle_enforces_429_and_is_isolated(self):
        """Repeated invalid attempts exceed the configured 5/min limit and return HTTP 429 while unrelated endpoints remain 200."""
        self.client.force_authenticate(user=self.user)

        for _ in range(5):
            resp = self.client.post(
                "/api/v1/auth/change-password/",
                {
                    "currentPassword": "WrongCurrentPass!123",
                    "newPassword": "AnotherValidPass!2027",
                    "confirmPassword": "AnotherValidPass!2027",
                },
                format="json",
            )
            self.assertEqual(resp.status_code, status.HTTP_400_BAD_REQUEST)

        # 6th attempt within the same minute must return HTTP 429 Too Many Requests
        throttled = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "WrongCurrentPass!123",
                "newPassword": "AnotherValidPass!2027",
                "confirmPassword": "AnotherValidPass!2027",
            },
            format="json",
        )
        self.assertEqual(throttled.status_code, status.HTTP_429_TOO_MANY_REQUESTS)

        # Unrelated endpoint must remain unaffected (200 OK)
        me_resp = self.client.get("/api/v1/auth/me/")
        self.assertEqual(me_resp.status_code, status.HTTP_200_OK)

    def test_dep05_legitimate_password_change_succeeds_under_throttle(self):
        """Legitimate user within the 5/min throttle budget changes password cleanly with HTTP 200."""
        self.client.force_authenticate(user=self.user)
        resp = self.client.post(
            "/api/v1/auth/change-password/",
            {
                "currentPassword": "InitialThrottlePass!2026",
                "newPassword": "LegitUpdatedPass!2027",
                "confirmPassword": "LegitUpdatedPass!2027",
            },
            format="json",
        )
        self.assertEqual(resp.status_code, status.HTTP_200_OK)
        self.assertTrue(resp.data.get("success"))
