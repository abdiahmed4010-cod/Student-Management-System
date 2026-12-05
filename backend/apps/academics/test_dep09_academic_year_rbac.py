"""
DEP-09 Automated Security & Lifecycle Test Matrix:
Academic Year RBAC, Authentication, Active-User Enforcement, Closed-Year Immutability,
Date/Overlap Validation, Dependency Protection, and Single-Current Concurrency Invariant.

Uses isolated in-memory SQLite fixtures only.
"""

import datetime
import threading
import uuid
from decimal import Decimal
from types import SimpleNamespace

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.test import TransactionTestCase
from rest_framework import status
from rest_framework.test import APITestCase, APIRequestFactory

from apps.academics.models import (
    AcademicYear,
    Classroom,
    Subject,
    set_current_academic_year,
)
from apps.accounts.models import UserPermission
from apps.accounts.permissions import CanManageAcademicYears
from apps.accounts.rbac import provision_user_permissions
from apps.attendance.models import AttendanceRecord
from apps.examinations.models import Examination
from apps.finances.models import FeeStructure
from apps.finances.services import generate_student_invoice, process_payment
from apps.students.models import Student

User = get_user_model()


def _grant(user, module, **flags):
    defaults = {
        "can_view": False,
        "can_add": False,
        "can_edit": False,
        "can_delete": False,
        "can_import": False,
        "can_print": False,
        "can_export": False,
    }
    defaults.update(flags)
    UserPermission.objects.update_or_create(user=user, module=module, defaults=defaults)


class DEP09AcademicYearRBACAndLifecycleTests(APITestCase):
    def setUp(self):
        cache.clear()
        self.superuser = User.objects.create_superuser(
            email="dep09.super@test.com",
            password="StrongPassword123!",
            full_name="DEP09 Superuser",
        )
        self.full_admin = self._make_user("dep09.fulladmin", "ADMIN")
        provision_user_permissions(self.full_admin, "full_admin")

        self.no_perm_admin = self._make_user("dep09.noperm", "ADMIN")
        self.inactive_admin = User.objects.create_user(
            email="dep09.inactive@test.com",
            password="StrongPassword123!",
            full_name="Inactive Admin",
            role="ADMIN",
            is_active=False,
            status="Deactivated",
        )
        provision_user_permissions(self.inactive_admin, "full_admin")

        self.teacher_with_read = self._make_user("dep09.teacher.read", "TEACHER")
        provision_user_permissions(self.teacher_with_read, "teacher_default")

        self.teacher_no_perm = self._make_user("dep09.teacher.none", "TEACHER")

        self.inactive_teacher = User.objects.create_user(
            email="dep09.teacher.inactive@test.com",
            password="StrongPassword123!",
            full_name="Inactive Teacher",
            role="TEACHER",
            is_active=False,
            status="Deactivated",
        )
        provision_user_permissions(self.inactive_teacher, "teacher_default")

        # Seed deterministic Academic Years: closed historical, active current, open planned
        self.current_year, _ = AcademicYear.objects.get_or_create(
            name="2026-2027",
            defaults={
                "start_date": datetime.date(2026, 9, 1),
                "end_date": datetime.date(2027, 6, 30),
                "status": "ACTIVE",
                "is_current": True,
            },
        )
        self.current_year.start_date = datetime.date(2026, 9, 1)
        self.current_year.end_date = datetime.date(2027, 6, 30)
        self.current_year.status = "ACTIVE"
        self.current_year.is_current = True
        self.current_year.save()

        self.closed_year = AcademicYear.objects.create(
            name="2024-2025",
            start_date=datetime.date(2024, 9, 1),
            end_date=datetime.date(2025, 6, 30),
            status="COMPLETED",
            is_current=False,
        )
        self.planned_year = AcademicYear.objects.create(
            name="2027-2028",
            start_date=datetime.date(2027, 9, 1),
            end_date=datetime.date(2028, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        self.deletable_year = AcademicYear.objects.create(
            name="2028-2029",
            start_date=datetime.date(2028, 9, 1),
            end_date=datetime.date(2029, 6, 30),
            status="PLANNED",
            is_current=False,
        )

    def tearDown(self):
        cache.clear()

    def _make_user(self, prefix, role):
        return User.objects.create_user(
            email=f"{prefix}@test.com",
            password="StrongPassword123!",
            full_name=prefix,
            role=role,
        )

    def _snapshot(self):
        return list(
            AcademicYear.objects.order_by("name").values(
                "id", "name", "start_date", "end_date", "status", "is_current"
            )
        )

    # ---------------------------------------------------------------------
    # 1. Authentication & Active-User Checks
    # ---------------------------------------------------------------------

    def test_unauthenticated_requests_rejected_401_across_all_endpoints(self):
        self.client.force_authenticate(user=None)
        before = self._snapshot()
        endpoints = [
            ("GET", "/api/v1/academic-years/", None),
            ("GET", f"/api/v1/academic-years/{self.current_year.id}/", None),
            ("GET", "/api/v1/academic-years/current/", None),
            ("POST", "/api/v1/academic-years/", {"name": "2030-2031", "startDate": "2030-09-01", "endDate": "2031-06-30"}),
            ("PATCH", f"/api/v1/academic-years/{self.planned_year.id}/", {"name": "2027-X"}),
            ("PUT", f"/api/v1/academic-years/{self.planned_year.id}/", {"name": "2027-2028", "startDate": "2027-09-01", "endDate": "2028-06-30", "status": "PLANNED"}),
            ("DELETE", f"/api/v1/academic-years/{self.deletable_year.id}/", None),
            ("POST", f"/api/v1/academic-years/{self.planned_year.id}/set-current/", {}),
            ("POST", f"/api/v1/academic-years/{self.planned_year.id}/close/", {}),
            ("GET", "/api/v1/classes/academic-years/", None),
        ]
        for method, url, payload in endpoints:
            res = getattr(self.client, method.lower())(url, payload, format="json") if payload is not None else getattr(self.client, method.lower())(url)
            self.assertEqual(res.status_code, status.HTTP_401_UNAUTHORIZED, f"{method} {url} should return 401")
        self.assertEqual(self._snapshot(), before)

    def test_inactive_admin_and_inactive_teacher_rejected_across_all_endpoints(self):
        before = self._snapshot()
        for actor in (self.inactive_admin, self.inactive_teacher):
            self.client.force_authenticate(user=actor)
            for method, url, payload in [
                ("GET", "/api/v1/academic-years/", None),
                ("GET", "/api/v1/academic-years/current/", None),
                ("POST", "/api/v1/academic-years/", {"name": "2031-2032", "startDate": "2031-09-01", "endDate": "2032-06-30"}),
                ("PATCH", f"/api/v1/academic-years/{self.planned_year.id}/", {"startDate": "2027-09-02"}),
                ("POST", f"/api/v1/academic-years/{self.planned_year.id}/set-current/", {}),
                ("POST", f"/api/v1/academic-years/{self.planned_year.id}/close/", {}),
                ("DELETE", f"/api/v1/academic-years/{self.deletable_year.id}/", None),
                ("GET", "/api/v1/classes/academic-years/", None),
            ]:
                res = getattr(self.client, method.lower())(url, payload, format="json") if payload is not None else getattr(self.client, method.lower())(url)
                self.assertIn(
                    res.status_code,
                    (status.HTTP_401_UNAUTHORIZED, status.HTTP_403_FORBIDDEN),
                    f"Inactive {actor.email} should be rejected on {method} {url}",
                )
        self.assertEqual(self._snapshot(), before)

    # ---------------------------------------------------------------------
    # 2. Granular Permission Matrix (ADMIN & TEACHER)
    # ---------------------------------------------------------------------

    def test_read_permissions_admin_with_and_without_view_and_teacher_matrix(self):
        # ADMIN with settings.can_view -> allowed (including historical closed year)
        adm_settings_view = self._make_user("dep09.adm.sview", "ADMIN")
        _grant(adm_settings_view, "settings", can_view=True)
        self.client.force_authenticate(user=adm_settings_view)
        self.assertEqual(self.client.get("/api/v1/academic-years/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(f"/api/v1/academic-years/{self.closed_year.id}/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/academic-years/current/").status_code, status.HTTP_200_OK)

        # ADMIN with classes.can_view -> read-only allowed
        adm_cls_view = self._make_user("dep09.adm.cview", "ADMIN")
        _grant(adm_cls_view, "classes", can_view=True)
        self.client.force_authenticate(user=adm_cls_view)
        self.assertEqual(self.client.get("/api/v1/academic-years/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/classes/academic-years/").status_code, status.HTTP_200_OK)

        # ADMIN without view permission -> denied on all read endpoints
        self.client.force_authenticate(user=self.no_perm_admin)
        self.assertEqual(self.client.get("/api/v1/academic-years/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get(f"/api/v1/academic-years/{self.closed_year.id}/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/v1/academic-years/current/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/v1/classes/academic-years/").status_code, status.HTTP_403_FORBIDDEN)

        # TEACHER with explicit classes.can_view -> read-only allowed, ALL writes denied
        before = self._snapshot()
        self.client.force_authenticate(user=self.teacher_with_read)
        self.assertEqual(self.client.get("/api/v1/academic-years/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get(f"/api/v1/academic-years/{self.closed_year.id}/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/academic-years/current/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/v1/classes/academic-years/").status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.post("/api/v1/academic-years/", {"name": "2030-2031", "startDate": "2030-09-01", "endDate": "2031-06-30"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.patch(f"/api/v1/academic-years/{self.planned_year.id}/", {"startDate": "2027-09-02"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self.client.post(f"/api/v1/academic-years/{self.planned_year.id}/set-current/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.post(f"/api/v1/academic-years/{self.planned_year.id}/close/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.delete(f"/api/v1/academic-years/{self.deletable_year.id}/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self._snapshot(), before)

        # TEACHER without classes.can_view -> denied even on reads
        self.client.force_authenticate(user=self.teacher_no_perm)
        self.assertEqual(self.client.get("/api/v1/academic-years/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/v1/academic-years/current/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self.client.get("/api/v1/classes/academic-years/").status_code, status.HTTP_403_FORBIDDEN)

    def test_create_permission_with_and_without_can_add_and_is_current_bypass_blocked(self):
        # ADMIN without settings.can_add -> 403
        adm_no_add = self._make_user("dep09.adm.noadd", "ADMIN")
        _grant(adm_no_add, "settings", can_view=True, can_edit=True, can_delete=True)
        before = self._snapshot()
        self.client.force_authenticate(user=adm_no_add)
        res = self.client.post(
            "/api/v1/academic-years/",
            {"name": "2030-2031", "startDate": "2030-09-01", "endDate": "2031-06-30"},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self._snapshot(), before)

        # ADMIN with settings.can_add ONLY -> non-current create succeeds, but isCurrent=True create denied (requires can_edit)
        adm_add_only = self._make_user("dep09.adm.addonly", "ADMIN")
        _grant(adm_add_only, "settings", can_view=True, can_add=True)
        self.client.force_authenticate(user=adm_add_only)
        bypass_res = self.client.post(
            "/api/v1/academic-years/",
            {"name": "2030-2031", "startDate": "2030-09-01", "endDate": "2031-06-30", "isCurrent": True},
            format="json",
        )
        self.assertEqual(bypass_res.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self._snapshot(), before)

        ok_res = self.client.post(
            "/api/v1/academic-years/",
            {"name": "2030-2031", "startDate": "2030-09-01", "endDate": "2031-06-30", "isCurrent": False},
            format="json",
        )
        self.assertEqual(ok_res.status_code, status.HTTP_201_CREATED)
        self.assertEqual(ok_res.data["name"], "2030-2031")

    def test_edit_set_current_and_close_permissions_with_and_without_can_edit(self):
        # ADMIN without settings.can_edit -> denied on PATCH, PUT, set-current, close
        adm_no_edit = self._make_user("dep09.adm.noedit", "ADMIN")
        _grant(adm_no_edit, "settings", can_view=True, can_add=True, can_delete=True)
        before = self._snapshot()
        self.client.force_authenticate(user=adm_no_edit)

        self.assertEqual(
            self.client.patch(f"/api/v1/academic-years/{self.planned_year.id}/", {"startDate": "2027-09-05"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.put(
                f"/api/v1/academic-years/{self.planned_year.id}/",
                {"name": "2027-2028", "startDate": "2027-09-05", "endDate": "2028-06-30", "status": "PLANNED"},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(f"/api/v1/academic-years/{self.planned_year.id}/set-current/").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/academic-years/{self.current_year.id}/close/",
                {"replacement_year_id": str(self.planned_year.id)},
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self._snapshot(), before)

        # ADMIN with settings.can_edit -> allowed on PATCH, set-current, close; denied on create/delete
        adm_edit = self._make_user("dep09.adm.edit", "ADMIN")
        _grant(adm_edit, "settings", can_view=True, can_edit=True)
        self.client.force_authenticate(user=adm_edit)

        patch_res = self.client.patch(
            f"/api/v1/academic-years/{self.planned_year.id}/",
            {"startDate": "2027-09-05"},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.data["startDate"], "2027-09-05")

        sc_res = self.client.post(f"/api/v1/academic-years/{self.planned_year.id}/set-current/")
        self.assertEqual(sc_res.status_code, status.HTTP_200_OK)
        self.assertTrue(sc_res.data["isCurrent"])

        close_res = self.client.post(
            f"/api/v1/academic-years/{self.planned_year.id}/close/",
            {"replacement_year_id": str(self.deletable_year.id)},
            format="json",
        )
        self.assertEqual(close_res.status_code, status.HTTP_200_OK)
        self.assertEqual(close_res.data["status"], "COMPLETED")
        self.assertFalse(close_res.data["isCurrent"])

        # Edit-only admin cannot delete or create
        self.assertEqual(self.client.delete(f"/api/v1/academic-years/{self.deletable_year.id}/").status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(
            self.client.post("/api/v1/academic-years/", {"name": "2032-2033", "startDate": "2032-09-01", "endDate": "2033-06-30"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

    def test_delete_permission_with_and_without_can_delete(self):
        adm_no_del = self._make_user("dep09.adm.nodel", "ADMIN")
        _grant(adm_no_del, "settings", can_view=True, can_add=True, can_edit=True)
        before = self._snapshot()
        self.client.force_authenticate(user=adm_no_del)
        res_denied = self.client.delete(f"/api/v1/academic-years/{self.deletable_year.id}/")
        self.assertEqual(res_denied.status_code, status.HTTP_403_FORBIDDEN)
        self.assertEqual(self._snapshot(), before)

        adm_del = self._make_user("dep09.adm.del", "ADMIN")
        _grant(adm_del, "settings", can_view=True, can_delete=True)
        self.client.force_authenticate(user=adm_del)
        res_ok = self.client.delete(f"/api/v1/academic-years/{self.deletable_year.id}/")
        self.assertEqual(res_ok.status_code, status.HTTP_204_NO_CONTENT)
        self.assertFalse(AcademicYear.objects.filter(pk=self.deletable_year.pk).exists())

    def test_unknown_action_fails_closed(self):
        perm = CanManageAcademicYears()
        factory = APIRequestFactory()
        req = factory.post("/api/v1/academic-years/unknown/")
        req.user = self.full_admin  # Non-superuser ADMIN with all permissions
        view = SimpleNamespace(action="unsupported_custom_action")
        self.assertFalse(perm.has_permission(req, view))

    # ---------------------------------------------------------------------
    # 3. Lifecycle Security & Validation Integrity
    # ---------------------------------------------------------------------

    def test_closed_year_cannot_be_edited_or_reopened_via_patch_put_set_current_or_replacement(self):
        self.client.force_authenticate(user=self.full_admin)
        before = self._snapshot()

        # PATCH on closed year -> 400
        patch_res = self.client.patch(
            f"/api/v1/academic-years/{self.closed_year.id}/",
            {"startDate": "2024-09-02", "status": "ACTIVE"},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(patch_res.data.get("code"), "closed_academic_year_immutable")

        # PUT on closed year -> 400
        put_res = self.client.put(
            f"/api/v1/academic-years/{self.closed_year.id}/",
            {"name": "2024-2025", "startDate": "2024-09-02", "endDate": "2025-06-30", "status": "PLANNED"},
            format="json",
        )
        self.assertEqual(put_res.status_code, status.HTTP_400_BAD_REQUEST)

        # set-current on closed year -> 400
        sc_res = self.client.post(f"/api/v1/academic-years/{self.closed_year.id}/set-current/")
        self.assertEqual(sc_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(sc_res.data.get("code"), "closed_academic_year")

        # Using closed year as replacement when closing current year -> 400
        rep_res = self.client.post(
            f"/api/v1/academic-years/{self.current_year.id}/close/",
            {"replacement_year_id": str(self.closed_year.id)},
            format="json",
        )
        self.assertEqual(rep_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(rep_res.data.get("code"), "invalid_replacement_year")

        self.assertEqual(self._snapshot(), before)

    def test_cannot_close_current_year_via_patch_bypass(self):
        self.client.force_authenticate(user=self.full_admin)
        before = self._snapshot()
        res1 = self.client.patch(
            f"/api/v1/academic-years/{self.current_year.id}/",
            {"status": "COMPLETED"},
            format="json",
        )
        self.assertEqual(res1.status_code, status.HTTP_400_BAD_REQUEST)
        res2 = self.client.patch(
            f"/api/v1/academic-years/{self.current_year.id}/",
            {"isCurrent": False},
            format="json",
        )
        self.assertEqual(res2.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(self._snapshot(), before)

    def test_validation_duplicates_invalid_dates_overlaps_and_invalid_ids(self):
        self.client.force_authenticate(user=self.full_admin)
        before = self._snapshot()

        # Duplicate label (case/whitespace)
        dup = self.client.post(
            "/api/v1/academic-years/",
            {"name": " 2026-2027 ", "startDate": "2035-09-01", "endDate": "2036-06-30"},
            format="json",
        )
        self.assertEqual(dup.status_code, status.HTTP_400_BAD_REQUEST)

        # Invalid date range (end <= start)
        bad_dates = self.client.post(
            "/api/v1/academic-years/",
            {"name": "2035-2036", "startDate": "2035-09-01", "endDate": "2035-09-01"},
            format="json",
        )
        self.assertEqual(bad_dates.status_code, status.HTTP_400_BAD_REQUEST)

        # Overlapping date range
        overlap = self.client.post(
            "/api/v1/academic-years/",
            {"name": "2027-Overlap", "startDate": "2027-10-01", "endDate": "2028-05-01"},
            format="json",
        )
        self.assertEqual(overlap.status_code, status.HTTP_400_BAD_REQUEST)

        # Invalid/nonexistent ID on set-current and close
        missing_id = uuid.uuid4()
        self.assertEqual(
            self.client.post(f"/api/v1/academic-years/{missing_id}/set-current/").status_code,
            status.HTTP_404_NOT_FOUND,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/academic-years/{self.current_year.id}/close/",
                {"replacement_year_id": "not-a-valid-uuid"},
                format="json",
            ).status_code,
            status.HTTP_400_BAD_REQUEST,
        )
        self.assertEqual(self._snapshot(), before)

    def test_repeated_set_current_and_repeated_close_preserve_history_and_other_years(self):
        self.client.force_authenticate(user=self.full_admin)

        # Seed historical records attached to current_year (student, class, attendance, exam, payment)
        cls = Classroom.objects.create(name="Grade 1", section="A", academic_year=self.current_year.name)
        sub = Subject.objects.create(classroom=cls, name="Quran", code="QUR1")
        student = Student.objects.create(
            admission_number="DEP09-STU-1",
            full_name="Zainab Ali",
            gender="Female",
            date_of_birth=datetime.date(2016, 1, 1),
            parent_phone="+252630001234",
            registration_date=datetime.date(2026, 9, 1),
            classroom=cls,
        )
        AttendanceRecord.objects.create(
            student=student, classroom=cls, date=datetime.date(2026, 9, 5), status="Present"
        )
        Examination.objects.create(
            classroom=cls, subject=sub, exam_type="Midterm",
            academic_year=self.current_year.name, recorded_date=datetime.date(2026, 10, 1),
        )
        fee = FeeStructure.objects.create(
            name="DEP09 Tuition", code="DEP09-FEE", fee_category="Monthly Fee", default_amount=Decimal("50.00")
        )
        inv = generate_student_invoice(
            student=student, month="2026-09", due_date=datetime.date(2026, 9, 30),
            fee_items=[{"fee_structure": fee, "amount": Decimal("50.00"), "description": "Tuition"}],
        )
        process_payment(
            student=student, invoice=inv, fee_category="Monthly Fee", month="2026-09",
            amount=Decimal("50.00"), payment_method="Cash", user=self.full_admin,
            idempotency_key="550e8400-e29b-41d4-a716-446655440999",
        )

        # Repeated set-current on already-current year is idempotent
        r1 = self.client.post(f"/api/v1/academic-years/{self.current_year.id}/set-current/")
        r2 = self.client.post(f"/api/v1/academic-years/{self.current_year.id}/set-current/")
        self.assertEqual(r1.status_code, status.HTTP_200_OK)
        self.assertEqual(r2.status_code, status.HTTP_200_OK)
        self.assertEqual(AcademicYear.objects.filter(is_current=True).count(), 1)

        # Close current_year with planned_year as replacement
        c1 = self.client.post(
            f"/api/v1/academic-years/{self.current_year.id}/close/",
            {"replacement_year_id": str(self.planned_year.id)},
            format="json",
        )
        self.assertEqual(c1.status_code, status.HTTP_200_OK)
        self.assertEqual(c1.data["status"], "COMPLETED")
        self.assertFalse(c1.data["isCurrent"])

        # Repeated close on now-closed year is safe and idempotent
        c2 = self.client.post(f"/api/v1/academic-years/{self.current_year.id}/close/")
        self.assertEqual(c2.status_code, status.HTTP_200_OK)
        self.assertEqual(c2.data["status"], "COMPLETED")

        # Closing current_year did NOT close deletable_year, and planned_year is sole current
        self.deletable_year.refresh_from_db()
        self.planned_year.refresh_from_db()
        self.assertEqual(self.deletable_year.status, "PLANNED")
        self.assertTrue(self.planned_year.is_current)
        self.assertEqual(AcademicYear.objects.filter(is_current=True).count(), 1)

        # All historical records remain completely preserved
        self.assertEqual(Student.objects.filter(pk=student.pk).count(), 1)
        self.assertEqual(AttendanceRecord.objects.filter(student=student).count(), 1)
        self.assertEqual(Examination.objects.filter(academic_year=self.current_year.name).count(), 1)
        self.assertEqual(inv.payments.count(), 1)

        # Closed year with dependencies cannot be deleted
        del_res = self.client.delete(f"/api/v1/academic-years/{self.current_year.id}/")
        self.assertEqual(del_res.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(del_res.data.get("code"), "academic_year_has_dependencies")
        self.assertTrue(AcademicYear.objects.filter(pk=self.current_year.pk).exists())


class DEP09ConcurrentSetCurrentTests(TransactionTestCase):
    def test_concurrent_set_current_service_preserves_single_current_invariant(self):
        y1 = AcademicYear.objects.create(
            name="2060-2061",
            start_date=datetime.date(2060, 9, 1),
            end_date=datetime.date(2061, 6, 30),
            status="ACTIVE",
            is_current=True,
        )
        y2 = AcademicYear.objects.create(
            name="2061-2062",
            start_date=datetime.date(2061, 9, 1),
            end_date=datetime.date(2062, 6, 30),
            status="PLANNED",
            is_current=False,
        )
        y3 = AcademicYear.objects.create(
            name="2062-2063",
            start_date=datetime.date(2062, 9, 1),
            end_date=datetime.date(2063, 6, 30),
            status="PLANNED",
            is_current=False,
        )

        def run_switch(year_id):
            try:
                set_current_academic_year(year_id)
            except Exception:
                # Contended closed-year rejection or SQLite lock contention is expected
                pass

        threads = [
            threading.Thread(target=run_switch, args=(y2.id,)),
            threading.Thread(target=run_switch, args=(y3.id,)),
            threading.Thread(target=run_switch, args=(y2.id,)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(AcademicYear.objects.filter(is_current=True).count(), 1)
        self.assertEqual(AcademicYear.objects.filter(is_current_slot=True).count(), 1)
