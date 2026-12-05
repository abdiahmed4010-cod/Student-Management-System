"""
Phase 2 / DEP-14 — Async Operations, Background Tasks & Certificates Security Tests.

Verifies:
1. Category-specific RBAC on certificate media upload/download (`certificates` module
   permission required; ADMIN with only students/settings permissions is denied;
   TEACHER and anonymous callers are denied).
2. Certificate storage isolation, MIME/magic-byte validation, path traversal blocking,
   and safe download headers (`nosniff`, `sandbox` CSP).
3. Idempotency and authorization of synchronous bulk operations:
   - `POST /api/v1/finances/monthly-fee-structures/generate-monthly-invoices/`
   - `POST /api/v1/students/promote/`
   - `POST /api/v1/attendance/batch/`
   - `POST /api/v1/examinations/save-marks/`
4. Resource exhaustion protection (`API_MAX_BULK_BATCH_SIZE`) on bulk endpoints.
"""

from decimal import Decimal
import tempfile
from pathlib import Path

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APIClient

from apps.academics.models import Classroom, Subject, Teacher
from apps.accounts.models import User, UserPermission
from apps.attendance.models import AttendanceRecord
from apps.examinations.models import Examination
from apps.finances.models import MonthlyFeeStructure, StudentInvoice
from apps.students.models import Student

MINIMAL_VALID_PDF = (
    b"%PDF-1.4\n"
    b"1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
    b"2 0 obj<</Type/Pages/Count 1/Kids[3 0 R]>>endobj\n"
    b"3 0 obj<</Type/Page/MediaBox[0 0 612 792]/Parent 2 0 R>>endobj\n"
    b"xref\n0 4\n0000000000 65535 f \n"
    b"trailer<</Size 4/Root 1 0 R>>\nstartxref\n170\n%%EOF\n"
)


class TestDEP14CertificateMediaRBAC(TestCase):
    """DEP-14.4 & DEP-14.5: Strict RBAC, storage isolation, and validation for certificates."""

    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.private_root = Path(self.tmp_dir.name) / "private_media"
        self.public_root = Path(self.tmp_dir.name) / "public_media"
        self.private_root.mkdir(parents=True, exist_ok=True)
        self.public_root.mkdir(parents=True, exist_ok=True)

        self.settings_override = override_settings(
            MEDIA_ROOT=str(self.public_root),
            PRIVATE_MEDIA_ROOT=str(self.private_root),
        )
        self.settings_override.enable()

        self.client = APIClient()
        self.cert_admin = User.objects.create_user(
            email="cert.admin.dep14@alimaama.edu",
            password="Str0ng!Cert#Admin99",
            full_name="Cert Admin",
            role="ADMIN",
        )
        UserPermission.objects.create(
            user=self.cert_admin,
            module="certificates",
            can_view=True,
            can_add=True,
            can_print=True,
            can_export=True,
        )

        # Admin with students & settings permissions, but NO certificates permission
        self.non_cert_admin = User.objects.create_user(
            email="nocert.admin.dep14@alimaama.edu",
            password="Str0ng!NoCert#Admin88",
            full_name="Non-Cert Admin",
            role="ADMIN",
        )
        UserPermission.objects.create(
            user=self.non_cert_admin,
            module="students",
            can_view=True,
            can_add=True,
        )
        UserPermission.objects.create(
            user=self.non_cert_admin,
            module="settings",
            can_view=True,
            can_add=True,
        )

        self.teacher_profile = Teacher.objects.create(
            full_name="Ustadh Bilal",
            phone="+252634409900",
            email="bilal.dep14@alimaama.edu",
            joined_date="2026-09-01",
        )
        self.teacher = User.objects.create_user(
            email="bilal.dep14@alimaama.edu",
            password="Str0ng!Teacher#Pass77",
            full_name="Ustadh Bilal",
            role="TEACHER",
            teacher=self.teacher_profile,
        )

    def tearDown(self):
        self.settings_override.disable()
        self.tmp_dir.cleanup()

    def test_certificate_upload_and_download_enforce_certificates_module_rbac(self):
        # 1. Anonymous denied
        pdf_anon = SimpleUploadedFile("cert.pdf", MINIMAL_VALID_PDF, content_type="application/pdf")
        r_anon = self.client.post(
            "/api/v1/media/documents/",
            {"category": "certificates", "file": pdf_anon},
            format="multipart",
        )
        self.assertEqual(r_anon.status_code, status.HTTP_401_UNAUTHORIZED)

        # 2. TEACHER denied
        self.client.force_authenticate(user=self.teacher)
        pdf_tch = SimpleUploadedFile("cert.pdf", MINIMAL_VALID_PDF, content_type="application/pdf")
        r_tch = self.client.post(
            "/api/v1/media/documents/",
            {"category": "certificates", "file": pdf_tch},
            format="multipart",
        )
        self.assertEqual(r_tch.status_code, status.HTTP_403_FORBIDDEN)

        # 3. ADMIN without certificates permission denied (even with students/settings perms!)
        self.client.force_authenticate(user=self.non_cert_admin)
        pdf_nocert = SimpleUploadedFile("cert.pdf", MINIMAL_VALID_PDF, content_type="application/pdf")
        r_nocert = self.client.post(
            "/api/v1/media/documents/",
            {"category": "certificates", "file": pdf_nocert},
            format="multipart",
        )
        self.assertEqual(r_nocert.status_code, status.HTTP_403_FORBIDDEN)

        # 4. ADMIN with certificates.add succeeds and stores under PRIVATE_MEDIA_ROOT/certificates/
        self.client.force_authenticate(user=self.cert_admin)
        pdf_ok = SimpleUploadedFile("grad_cert.pdf", MINIMAL_VALID_PDF, content_type="application/pdf")
        r_ok = self.client.post(
            "/api/v1/media/documents/",
            {"category": "certificates", "file": pdf_ok},
            format="multipart",
        )
        self.assertEqual(r_ok.status_code, status.HTTP_201_CREATED)
        stored_name = r_ok.data["filename"]
        self.assertTrue((self.private_root / "certificates" / stored_name).is_file())
        self.assertNotEqual(stored_name, "grad_cert.pdf")

        dl_url = f"/api/v1/media/documents/certificates/{stored_name}/"

        # 5. Authorized cert_admin downloads cleanly with hardened headers
        r_dl_ok = self.client.get(dl_url)
        self.assertEqual(r_dl_ok.status_code, status.HTTP_200_OK)
        self.assertEqual(r_dl_ok["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", r_dl_ok["Content-Security-Policy"])
        r_dl_ok.close()

        # 6. ADMIN without certificates.view is DENIED downloading the certificate
        self.client.force_authenticate(user=self.non_cert_admin)
        r_dl_nocert = self.client.get(dl_url)
        self.assertEqual(r_dl_nocert.status_code, status.HTTP_403_FORBIDDEN)

        # 7. TEACHER is DENIED downloading the certificate
        self.client.force_authenticate(user=self.teacher)
        r_dl_tch = self.client.get(dl_url)
        self.assertEqual(r_dl_tch.status_code, status.HTTP_403_FORBIDDEN)

        # 8. Anonymous is DENIED downloading the certificate
        self.client.force_authenticate(user=None)
        r_dl_anon = self.client.get(dl_url)
        self.assertEqual(r_dl_anon.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_certificate_upload_rejects_html_svg_and_traversal_download(self):
        self.client.force_authenticate(user=self.cert_admin)

        bad_html = SimpleUploadedFile("evil.html", b"<script>alert(1)</script>", content_type="text/html")
        r_html = self.client.post(
            "/api/v1/media/documents/",
            {"category": "certificates", "file": bad_html},
            format="multipart",
        )
        self.assertEqual(r_html.status_code, status.HTTP_400_BAD_REQUEST)

        bad_cat = self.client.get("/api/v1/media/documents/invalid_cat/test.pdf/")
        self.assertEqual(bad_cat.status_code, status.HTTP_400_BAD_REQUEST)

        trav = self.client.get("/api/v1/media/documents/certificates/..%2Fsettings.py/")
        self.assertIn(trav.status_code, {status.HTTP_400_BAD_REQUEST, status.HTTP_404_NOT_FOUND})


class TestDEP14BulkOperationsReliabilityAndBounds(TestCase):
    """DEP-14.3 & DEP-14.9: Bulk operation authorization, idempotency, atomicity, and batch caps."""

    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_superuser(
            email="bulk.admin.dep14@alimaama.edu",
            password="Str0ng!Bulk#Admin99",
            full_name="Bulk Admin",
        )
        self.teacher_profile = Teacher.objects.create(
            full_name="Ustadh Hassan",
            phone="+252634408811",
            email="hassan.dep14@alimaama.edu",
            joined_date="2026-09-01",
        )
        self.teacher = User.objects.create_user(
            email="hassan.dep14@alimaama.edu",
            password="Str0ng!Bulk#Teacher88",
            full_name="Ustadh Hassan",
            role="TEACHER",
            teacher=self.teacher_profile,
        )
        self.cls_a = Classroom.objects.create(name="Grade 1A", academic_year="2026-2027")
        self.cls_b = Classroom.objects.create(name="Grade 2A", academic_year="2026-2027")
        self.subject = Subject.objects.create(name="Quran", code="QRN-14", classroom=self.cls_a)
        self.s1 = Student.objects.create(
            full_name="Student One",
            gender="Male",
            date_of_birth="2016-01-10",
            parent_phone="+252631111111",
            classroom=self.cls_a,
            registration_date="2026-09-01",
        )
        self.s2 = Student.objects.create(
            full_name="Student Two",
            gender="Female",
            date_of_birth="2016-02-15",
            parent_phone="+252632222222",
            classroom=self.cls_a,
            registration_date="2026-09-01",
        )
        self.s3 = Student.objects.create(
            full_name="Student Three",
            gender="Male",
            date_of_birth="2016-03-20",
            parent_phone="+252633333333",
            classroom=self.cls_a,
            registration_date="2026-09-01",
        )

    def test_monthly_invoice_generation_is_authorized_and_idempotent(self):
        url = "/api/v1/finances/monthly-fee-structures/generate-monthly-invoices/"

        # Anonymous denied
        self.assertEqual(
            self.client.post(url, {"month": "2026-10"}, format="json").status_code,
            status.HTTP_401_UNAUTHORIZED,
        )

        # Teacher denied
        self.client.force_authenticate(user=self.teacher)
        self.assertEqual(
            self.client.post(url, {"month": "2026-10"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )

        # Admin creates fee plan via API and generates invoices twice -> second run creates 0 duplicates
        self.client.force_authenticate(user=self.admin)
        plan_resp = self.client.post(
            "/api/v1/finances/monthly-fee-structures/",
            {
                "classroom": str(self.cls_a.id),
                "academic_year": "2026-2027",
                "effective_from": "2026-09-01",
                "monthly_fee": "45.00",
                "currency": "USD",
            },
            format="json",
        )
        self.assertEqual(plan_resp.status_code, status.HTTP_201_CREATED)

        r1 = self.client.post(url, {"month": "2026-10"}, format="json")
        self.assertEqual(r1.status_code, status.HTTP_200_OK)
        self.assertEqual(r1.data["generated"], 3)
        self.assertEqual(r1.data["already_exists"], 0)
        self.assertEqual(StudentInvoice.objects.filter(month="2026-10").count(), 3)

        r2 = self.client.post(url, {"month": "2026-10"}, format="json")
        self.assertEqual(r2.status_code, status.HTTP_200_OK)
        self.assertEqual(r2.data["generated"], 0)
        self.assertEqual(r2.data["already_exists"], 3)
        self.assertEqual(StudentInvoice.objects.filter(month="2026-10").count(), 3)

        # Invalid month rejected cleanly
        r_bad = self.client.post(url, {"month": "not-a-month"}, format="json")
        self.assertEqual(r_bad.status_code, status.HTTP_400_BAD_REQUEST)

    @override_settings(API_MAX_BULK_BATCH_SIZE=2)
    def test_bulk_endpoints_enforce_batch_size_cap_without_partial_writes(self):
        self.client.force_authenticate(user=self.admin)

        # 1. Bulk student promotion cap
        r_promo = self.client.post(
            "/api/v1/students/promote/",
            {
                "sourceClassId": str(self.cls_a.id),
                "destinationClassId": str(self.cls_b.id),
                "academicYear": "2026-2027",
                "studentIds": [str(self.s1.id), str(self.s2.id), str(self.s3.id)],
            },
            format="json",
        )
        self.assertEqual(r_promo.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Student.objects.filter(classroom=self.cls_b).count(), 0)

        # 2. Bulk attendance cap
        r_att = self.client.post(
            "/api/v1/attendance/batch/",
            {
                "classId": str(self.cls_a.id),
                "date": "2026-10-05",
                "studentStatusMap": {
                    str(self.s1.id): "Present",
                    str(self.s2.id): "Present",
                    str(self.s3.id): "Absent",
                },
            },
            format="json",
        )
        self.assertEqual(r_att.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(AttendanceRecord.objects.count(), 0)

        # 3. Bulk examination marks cap
        r_marks = self.client.post(
            "/api/v1/examinations/save-marks/",
            {
                "classId": str(self.cls_a.id),
                "subjectId": str(self.subject.id),
                "examType": "Midterm",
                "academicYear": "2026-2027",
                "marks": {
                    str(self.s1.id): {"score": 80},
                    str(self.s2.id): {"score": 85},
                    str(self.s3.id): {"score": 90},
                },
            },
            format="json",
        )
        self.assertEqual(r_marks.status_code, status.HTTP_400_BAD_REQUEST)
        self.assertEqual(Examination.objects.count(), 0)
