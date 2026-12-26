from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.publicapi import views

router = DefaultRouter()
router.register('keys', views.ApiKeyViewSet, basename='api-key')
router.register('webhooks', views.WebhookEndpointViewSet, basename='webhook')
router.register('deliveries', views.WebhookDeliveryViewSet, basename='webhook-delivery')

urlpatterns = [
    path('', include(router.urls)),
    path('events/', views.api_events, name='api-events'),
    path('modules/', views.api_modules, name='api-modules'),
]
