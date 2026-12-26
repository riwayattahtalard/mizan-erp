# backend/apps/billing/admin.py
from django.contrib import admin
from .models import Invoice, InvoiceItem, Payment, SalesOrder, SalesOrderItem
from apps.fiscal.models import TaxRate


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 1
    readonly_fields = ['line_subtotal', 'discount_amount', 'tax_amount', 'fodec_amount', 'line_total']


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = [
        'invoice_number', 'contact', 'invoice_date', 'due_date', 
        'status', 'total_amount', 'paid_amount', 'remaining_amount'
    ]
    list_filter = ['status', 'invoice_date', 'due_date', 'company']
    search_fields = ['invoice_number', 'contact__name', 'contact__company_name']
    readonly_fields = [
        'invoice_number', 'journal_reference', 'subtotal_ht', 'total_tax', 
        'fodec_amount', 'stamp_duty', 'total_discount', 'total_amount', 'paid_amount', 
        'remaining_amount', 'sent_at', 'payment_registered_at'
    ]
    inlines = [InvoiceItemInline]
    date_hierarchy = 'invoice_date'
    ordering = ['-invoice_date', '-created_at']
    
    fieldsets = (
        ('Basic Information', {
            'fields': (
                'invoice_number', 'journal_reference', 'company', 'contact',
                'invoice_date', 'due_date', 'status', 'currency'
            )
        }),
        ('Financial Details', {
            'fields': (
                'subtotal_ht', 'total_tax', 'fodec_amount', 'stamp_duty', 'total_discount',
                'total_amount', 'paid_amount', 'remaining_amount'
            )
        }),
        ('Additional Information', {
            'fields': (
                'sales_team', 'assigned_user', 'notes', 'internal_notes'
            )
        }),
        ('Timestamps', {
            'fields': ('sent_at', 'payment_registered_at', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    def get_readonly_fields(self, request, obj=None):
        # Make created_at and updated_at readonly
        readonly = list(self.readonly_fields)
        if obj:  # editing an existing object
            readonly.extend(['created_at', 'updated_at'])
        return readonly


@admin.register(InvoiceItem)
class InvoiceItemAdmin(admin.ModelAdmin):
    list_display = [
        'invoice', 'description', 'quantity', 'unit_price', 
        'discount_percent', 'line_total', 'tax_amount'
    ]
    list_filter = ['invoice__company', 'tax_rate']
    search_fields = ['description', 'invoice__invoice_number']
    readonly_fields = ['line_subtotal', 'discount_amount', 'tax_amount', 'fodec_amount', 'line_total']


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = [
        'payment_number', 'invoice', 'amount', 'payment_method',
        'status', 'payment_date', 'recorded_by'
    ]
    list_filter = ['status', 'payment_method', 'payment_date', 'company']
    search_fields = ['payment_number', 'invoice__invoice_number', 'reference']
    readonly_fields = ['payment_number', 'processed_at']
    date_hierarchy = 'payment_date'
    ordering = ['-payment_date', '-created_at']
    
    fieldsets = (
        ('Payment Information', {
            'fields': (
                'payment_number', 'invoice', 'contact', 'amount', 'currency'
            )
        }),
        ('Payment Details', {
            'fields': (
                'payment_method', 'status', 'payment_date', 'reference', 'notes'
            )
        }),
        ('System Information', {
            'fields': ('company', 'recorded_by', 'processed_at'),
            'classes': ('collapse',)
        }),
    )


class SalesOrderItemInline(admin.TabularInline):
    model = SalesOrderItem
    extra = 1
    readonly_fields = ['line_subtotal', 'discount_amount', 'tax_amount', 'fodec_amount', 'line_total']


@admin.register(SalesOrder)
class SalesOrderAdmin(admin.ModelAdmin):
    list_display = [
        'order_number', 'contact', 'order_date', 'validity_date', 
        'status', 'total_amount', 'vendor'
    ]
    list_filter = ['status', 'order_date', 'validity_date', 'company', 'tax_regime']
    search_fields = ['order_number', 'contact__name', 'contact__company_name']
    readonly_fields = [
        'order_number', 'subtotal_ht', 'total_tax', 'fodec_amount',
        'stamp_duty', 'total_discount', 'total_amount', 
        'sent_at', 'confirmed_at', 'converted_at'
    ]
    inlines = [SalesOrderItemInline]
    date_hierarchy = 'order_date'
    ordering = ['-order_date', '-created_at']
    
    fieldsets = (
        ('Basic Information', {
            'fields': (
                'order_number', 'company', 'contact', 'order_date', 
                'validity_date', 'status', 'currency'
            )
        }),
        ('Payment & Delivery', {
            'fields': (
                'payment_terms', 'delivery_policy', 'deliver_on_availability'
            )
        }),
        ('Sales Information', {
            'fields': (
                'vendor', 'sales_team', 'client_reference', 'tax_regime'
            )
        }),
        ('Financial Details', {
            'fields': (
                'subtotal_ht', 'total_tax', 'fodec_amount', 'stamp_duty', 
                'total_discount', 'total_amount'
            )
        }),
        ('Additional Information', {
            'fields': ('notes', 'internal_notes')
        }),
        ('Conversion', {
            'fields': ('converted_invoice', 'converted_at'),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('sent_at', 'confirmed_at', 'created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )
    
    def get_readonly_fields(self, request, obj=None):
        readonly = list(self.readonly_fields)
        if obj:  # editing an existing object
            readonly.extend(['created_at', 'updated_at'])
        return readonly


@admin.register(SalesOrderItem)
class SalesOrderItemAdmin(admin.ModelAdmin):
    list_display = [
        'sales_order', 'description', 'quantity', 'unit_price', 
        'discount_percent', 'line_total', 'tax_amount', 'fodec_amount'
    ]
    list_filter = ['sales_order__company', 'tax_rate', 'apply_fodec']
    search_fields = ['description', 'sales_order__order_number']
    readonly_fields = ['line_subtotal', 'discount_amount', 'tax_amount', 'fodec_amount', 'line_total']


# TaxRate admin is registered in apps.fiscal.admin