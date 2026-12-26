# backend/apps/fiscal/admin.py
from django.contrib import admin
from .models import (
    FiscalData, FiscalYear, ObligationFiling, TaxRate,
)


@admin.register(FiscalData)
class FiscalDataAdmin(admin.ModelAdmin):
    list_display = ['contact', 'company', 'unique_identifier', 'vat_number', 'is_vat_registered', 'is_active']
    list_filter = ['company', 'tax_regime', 'vat_regime', 'is_vat_registered', 'is_active']
    search_fields = ['contact__name', 'unique_identifier', 'vat_number', 'commerce_register']
    readonly_fields = ['fiscal_registration', 'vat_number', 'created_at', 'updated_at']
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('contact', 'company')
        }),
        ('Fiscal Identifiers', {
            'fields': ('unique_identifier', 'control_key', 'tva_code', 'category_code', 'establishment_number')
        }),
        ('Computed Fields', {
            'fields': ('fiscal_registration', 'vat_number'),
            'classes': ['collapse']
        }),
        ('Additional Registration', {
            'fields': ('commerce_register', 'cnss_number', 'customs_code'),
            'classes': ['collapse']
        }),
        ('Tax Information', {
            'fields': ('tax_regime', 'vat_regime', 'is_vat_registered', 'is_tax_resident')
        }),
        ('Status', {
            'fields': ('is_active', 'validated_at', 'validated_by')
        }),
    )


@admin.register(FiscalYear)
class FiscalYearAdmin(admin.ModelAdmin):
    list_display = ['name', 'company', 'start_date', 'end_date', 'is_current', 'is_closed']
    list_filter = ['company', 'is_current', 'is_closed']
    search_fields = ['name', 'company__name']
    ordering = ['company', '-start_date']


@admin.register(TaxRate)
class TaxRateAdmin(admin.ModelAdmin):
    list_display = ['name', 'company', 'tax_type', 'rate', 'effective_from', 'is_active']
    list_filter = ['company', 'tax_type', 'is_active']
    search_fields = ['name', 'company__name']
    ordering = ['company', 'tax_type', '-effective_from']

@admin.register(ObligationFiling)
class ObligationFilingAdmin(admin.ModelAdmin):
    """Pointage des échéances légales de la société (voir apps.fiscal.deadlines)."""

    list_display = ['company', 'code', 'period_key', 'due_date', 'filed_at', 'amount_paid']
    list_filter = ['company', 'code']
    search_fields = ['period_key', 'reference', 'company__name']
    date_hierarchy = 'due_date'
    ordering = ['-due_date']
