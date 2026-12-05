"""
Root URL configuration for the STUDENTLY Django backend (Stages 3.1+ & DEP-11).
"""

from django.conf import settings
from django.contrib import admin
from django.http import JsonResponse
from django.urls import include, path

from apps.core.media_views import ProtectedMediaDownloadView, ProtectedMediaUploadView
from apps.core.views import DashboardMetricsView
from config.admin_security import harden_default_admin_site

# Ensure Django Admin site access rules, bulk-action restrictions, and JWT token
# redaction are always enforced once apps/admin modules are discovered.
admin.autodiscover()
harden_default_admin_site()


def health_check(_request):
    """Basic foundation health endpoint (no database or auth dependencies)."""
    return JsonResponse({"status": "ok", "service": "studently-backend"})


urlpatterns = [
    path("health/", health_check, name="health-check"),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/users/", include("apps.accounts.user_urls")),
    path("api/v1/settings/", include("apps.core.urls")),
    path("api/v1/dashboard/metrics/", DashboardMetricsView.as_view(), name="dashboard-metrics"),
    path("api/v1/media/documents/", ProtectedMediaUploadView.as_view(), name="media-document-upload"),
    path(
        "api/v1/media/documents/<str:category>/<str:filename>/",
        ProtectedMediaDownloadView.as_view(),
        name="media-document-download",
    ),
    path("api/v1/academic-years/", include("apps.academics.academic_year_urls")),
    path("api/v1/classes/", include("apps.academics.class_urls")),
    path("api/v1/subjects/", include("apps.academics.subject_urls")),
    path("api/v1/teachers/", include("apps.academics.teacher_urls")),
    path("api/v1/students/", include("apps.students.urls")),
    path("api/v1/attendance/", include("apps.attendance.urls")),
    path("api/v1/examinations/", include("apps.examinations.urls")),
    path("api/v1/finances/", include("apps.finances.payment_urls")),
    path("api/v1/payments/", include("apps.finances.payment_urls")),
    path(settings.DJANGO_ADMIN_URL, admin.site.urls),
]
