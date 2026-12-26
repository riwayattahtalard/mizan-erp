from django.urls import path, include
from rest_framework.routers import DefaultRouter

from .views import (
    ArticleSupplierViewSet, PurchaseInvoiceViewSet, PurchaseOrderViewSet, supplier_unpaid,
    ocr_extract,
)

router = DefaultRouter()
router.register(r'article-suppliers', ArticleSupplierViewSet, basename='article-supplier')
router.register(r'invoices', PurchaseInvoiceViewSet, basename='purchase-invoice')
router.register(r'orders', PurchaseOrderViewSet, basename='purchase-order')

urlpatterns = [
    path('unpaid/', supplier_unpaid, name='supplier-unpaid'),
    path('ocr-extract/', ocr_extract, name='purchasing-ocr-extract'),
    path('', include(router.urls)),
]
