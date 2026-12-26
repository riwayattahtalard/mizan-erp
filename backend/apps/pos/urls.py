from django.urls import include, path
from rest_framework.routers import DefaultRouter

from apps.pos import views

router = DefaultRouter()
router.register('registers', views.RegisterViewSet, basename='pos-register')
router.register('sessions', views.RegisterSessionViewSet, basename='pos-session')
router.register('orders', views.OrderViewSet, basename='pos-order')
router.register('floors', views.FloorViewSet, basename='pos-floor')
router.register('tables', views.TableViewSet, basename='pos-table')

urlpatterns = [
    path('', include(router.urls)),
    path('catalog/', views.pos_catalog, name='pos-catalog'),
]
