from rest_framework.routers import DefaultRouter

from apps.customfields.views import CustomFieldDefinitionViewSet

router = DefaultRouter()
router.register('definitions', CustomFieldDefinitionViewSet, basename='custom-field')

urlpatterns = router.urls
