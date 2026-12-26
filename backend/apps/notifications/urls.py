from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    NotificationViewSet, NotificationSettingsViewSet, NotificationTemplateViewSet,
    PushDeviceViewSet,
)

router = DefaultRouter()
router.register(r'notifications', NotificationViewSet, basename='notification')
router.register(r'notification-settings', NotificationSettingsViewSet, basename='notification-settings')
router.register(r'notification-templates', NotificationTemplateViewSet, basename='notification-templates')
router.register(r'push-devices', PushDeviceViewSet, basename='push-device')

urlpatterns = [
    path('api/v1/', include(router.urls)),
]