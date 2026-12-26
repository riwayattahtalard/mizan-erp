# backend/apps/fiscal/views.py
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import filters, viewsets

from .models import FiscalData, FiscalYear, TaxRate
from .serializers import FiscalDataSerializer, FiscalYearSerializer, TaxRateSerializer
from apps.core.permissions import BASE_PERMISSIONS
from apps.core.mixins import CompanyFilterMixin


class FiscalDataViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """ViewSet for managing fiscal data"""
    queryset = FiscalData.objects.all()
    serializer_class = FiscalDataSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['tax_regime', 'vat_regime', 'is_vat_registered', 'is_active']
    search_fields = ['unique_identifier', 'fiscal_registration', 'vat_number', 'contact__name']
    ordering_fields = ['created_at', 'updated_at', 'validated_at']
    ordering = ['-created_at']

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related('contact', 'company', 'validated_by')


class FiscalYearViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """ViewSet for managing fiscal years"""
    queryset = FiscalYear.objects.all()
    serializer_class = FiscalYearSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.OrderingFilter]
    filterset_fields = ['is_current', 'is_closed']
    ordering_fields = ['start_date', 'end_date', 'created_at']
    ordering = ['-start_date']

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related('company', 'closed_by')


class TaxRateViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """ViewSet for managing tax rates"""
    queryset = TaxRate.objects.all()
    serializer_class = TaxRateSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['tax_type', 'is_active']
    search_fields = ['name', 'description']
    ordering_fields = ['effective_from', 'effective_to', 'rate']
    ordering = ['-effective_from']

    def get_queryset(self):
        queryset = super().get_queryset()
        return queryset.select_related('company')
