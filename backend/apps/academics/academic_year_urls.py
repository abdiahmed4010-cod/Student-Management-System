"""
Academic Year URLs.
"""
from rest_framework.routers import DefaultRouter
from apps.academics.views import AcademicYearViewSet

router = DefaultRouter()
router.register(r"", AcademicYearViewSet, basename="academic-year")

urlpatterns = router.urls
