from rest_framework.routers import DefaultRouter

from apps.reporting.views import ReportDefinitionViewSet

router = DefaultRouter()
router.register('reports', ReportDefinitionViewSet, basename='report-definition')

urlpatterns = router.urls
