# backend/apps/contacts/admin.py
from django.contrib import admin
from .models import Contact, ContactCategory, ContactTag, ContactAddress


@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display = ['name', 'company_name', 'company', 'is_customer', 'is_supplier', 'status', 'active']
    list_filter = ['company', 'is_company', 'is_customer', 'is_supplier', 'status', 'active']
    search_fields = ['name', 'company_name', 'email', 'phone', 'mobile']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('company', 'name', 'company_name', 'is_company', 'active')
        }),
        ('Contact Person', {
            'fields': ('contact_person_name', 'contact_person_title', 'contact_person_email', 'contact_person_phone'),
            'classes': ['collapse']
        }),
        ('Address', {
            'fields': ('street', 'street2', 'city', 'zip_code', 'state', 'country')
        }),
        ('Contact Information', {
            'fields': ('phone', 'mobile', 'fax', 'email', 'website')
        }),
        ('Classification', {
            'fields': ('is_customer', 'is_supplier', 'is_partner', 'category', 'status')
        }),
        ('Business Information', {
            'fields': ('customer_code', 'supplier_code', 'credit_limit', 'payment_terms'),
            'classes': ['collapse']
        }),
        ('Assignment', {
            'fields': ('assigned_user', 'created_by')
        }),
        ('Metadata', {
            'fields': ('created_at', 'updated_at'),
            'classes': ['collapse']
        }),
    )
    
    filter_horizontal = ['tags']


@admin.register(ContactCategory)
class ContactCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'company', 'color', 'is_active', 'sort_order']
    list_filter = ['company', 'is_active']
    search_fields = ['name', 'company__name']
    ordering = ['company', 'sort_order', 'name']


@admin.register(ContactTag)
class ContactTagAdmin(admin.ModelAdmin):
    list_display = ['name', 'company', 'color']
    list_filter = ['company']
    search_fields = ['name', 'company__name']
    ordering = ['company', 'name']


@admin.register(ContactAddress)
class ContactAddressAdmin(admin.ModelAdmin):
    list_display = ['contact', 'address_type', 'city', 'country', 'is_primary']
    list_filter = ['address_type', 'is_primary', 'country']
    search_fields = ['contact__name', 'city', 'street']