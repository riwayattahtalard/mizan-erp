from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.fleet import views

router = DefaultRouter()
router.register('vehicles', views.VehicleViewSet, basename='vehicle')
router.register('events', views.VehicleEventViewSet, basename='vehicle-event')

urlpatterns = [
    path('', include(router.urls)),
    path('summary/', views.fleet_summary, name='fleet-summary'),
    path('expiring/', views.fleet_expiring, name='fleet-expiring'),
]
