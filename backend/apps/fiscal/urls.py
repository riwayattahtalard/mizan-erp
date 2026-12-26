# backend/apps/fiscal/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import FiscalDataViewSet, FiscalYearViewSet, TaxRateViewSet

# Les déclarations se préparent en comptabilité (accounting/reports/monthly-tax)
# et leur dépôt se suit dans ObligationFiling (échéances, espace cabinet).
router = DefaultRouter()
router.register(r'data', FiscalDataViewSet, basename='fiscal-data')
router.register(r'years', FiscalYearViewSet, basename='fiscal-years')
router.register(r'rates', TaxRateViewSet, basename='tax-rates')

urlpatterns = [
    path('', include(router.urls)),
]
