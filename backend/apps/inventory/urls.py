# backend/apps/inventory/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter

from apps.inventory import views

router = DefaultRouter()
router.register(r'warehouses', views.WarehouseViewSet, basename='warehouse')
router.register(r'lots', views.StockLotViewSet, basename='stock-lot')
router.register(r'moves', views.StockMoveViewSet, basename='stock-move')
router.register(r'counts', views.StockCountViewSet, basename='stock-count')

urlpatterns = [
    path('', include(router.urls)),
    path('levels/', views.stock_levels, name='stock-levels'),
    path('expiring/', views.expiring_lots, name='stock-expiring'),
]
