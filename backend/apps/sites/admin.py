# backend/apps/sites/admin.py
from django.contrib import admin
from .models import Site, SiteCategory, SiteEquipment


@admin.register(Site)
class SiteAdmin(admin.ModelAdmin):
    list_display = ['code', 'designation', 'get_contacts_list', 'site_type', 'status', 'unit_price_per_passage_per_month']
    list_filter = ['company', 'site_type', 'status']
    search_fields = ['code', 'designation', 'address', 'contacts__name']
    readonly_fields = ['created_at', 'updated_at']
    filter_horizontal = ['contacts']
    
    def get_contacts_list(self, obj):
        return ", ".join([contact.get_display_name() for contact in obj.contacts.all()[:3]])
    get_contacts_list.short_description = 'Contacts'
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('company', 'contacts', 'code', 'designation', 'description')
        }),
        ('Location', {
            'fields': ('address', 'street', 'street2', 'city', 'zip_code', 'state', 'country')
        }),
        ('Geographic', {
            'fields': ('latitude', 'longitude'),
            'classes': ['collapse']
        }),
        ('Contact Information', {
            'fields': ('phone', 'email', 'contact_person')
        }),
        ('Classification', {
            'fields': ('site_type', 'category', 'status')
        }),
        ('Financial', {
            'fields': ('unit_price_per_passage_per_month', 'monthly_rent', 'security_deposit')
        }),
        ('Service Information', {
            'fields': ('service_frequency', 'capacity', 'area_sqm')
        }),
        ('Features', {
            'fields': ('has_security', 'has_parking', 'has_wifi', 'has_ac'),
            'classes': ['collapse']
        }),
        ('Assignment', {
            'fields': ('assigned_user', 'created_by')
        }),
        ('Dates', {
            'fields': ('activation_date', 'deactivation_date', 'last_visit_date', 'next_visit_date'),
            'classes': ['collapse']
        }),
    )


@admin.register(SiteCategory)
class SiteCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'company', 'color', 'is_active', 'sort_order']
    list_filter = ['company', 'is_active']
    search_fields = ['name', 'company__name']
    ordering = ['company', 'sort_order', 'name']


@admin.register(SiteEquipment)
class SiteEquipmentAdmin(admin.ModelAdmin):
    list_display = ['name', 'site', 'equipment_type', 'status', 'next_maintenance_date']
    list_filter = ['equipment_type', 'status', 'site']
    search_fields = ['name', 'brand', 'model', 'serial_number']
    readonly_fields = ['created_at', 'updated_at']