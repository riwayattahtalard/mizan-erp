# backend/apps/contracts/admin.py
from django.contrib import admin
from .models import Contract, ContractLine


@admin.register(Contract)
class ContractAdmin(admin.ModelAdmin):
    list_display = ['contract_number', 'title', 'contact', 'contract_type', 'status', 'start_date', 'end_date']
    list_filter = ['company', 'contract_type', 'status', 'payment_frequency']
    search_fields = ['contract_number', 'title', 'contact__name']
    readonly_fields = ['created_at', 'updated_at', 'total_invoiced', 'total_paid', 'outstanding_amount']
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('company', 'contact', 'contract_number', 'title', 'description')
        }),
        ('Contract Details', {
            'fields': ('contract_type', 'start_date', 'end_date', 'status')
        }),
        ('Renewal Settings', {
            'fields': ('auto_renewal', 'renewal_period_months', 'renewal_notice_days'),
            'classes': ['collapse']
        }),
        ('Financial Terms', {
            'fields': ('total_value', 'currency', 'payment_frequency', 'payment_terms_days')
        }),
        ('Financial Tracking', {
            'fields': ('total_invoiced', 'total_paid', 'outstanding_amount'),
            'classes': ['collapse']
        }),
        ('Assignment', {
            'fields': ('assigned_user', 'created_by', 'approved_by', 'approved_at')
        }),
        ('Performance', {
            'fields': ('performance_rating', 'client_satisfaction'),
            'classes': ['collapse']
        }),
    )
    
    inlines = []  # We'll add ContractLineInline here


class ContractLineInline(admin.TabularInline):
    model = ContractLine
    extra = 0
    readonly_fields = ['line_total']
    fields = ['article', 'site', 'description', 'quantity', 'unit_price', 'discount_percent', 'line_total']


# Add the inline to ContractAdmin
ContractAdmin.inlines = [ContractLineInline]


@admin.register(ContractLine)
class ContractLineAdmin(admin.ModelAdmin):
    list_display = ['contract', 'article', 'site', 'quantity', 'unit_price', 'line_total']
    list_filter = ['contract__company', 'article__article_type']
    search_fields = ['contract__contract_number', 'article__name']
    readonly_fields = ['line_total']

