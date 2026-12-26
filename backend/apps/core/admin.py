# backend/apps/core/admin.py
from django.contrib import admin
from .models import Country, Currency, ActivityLog


@admin.register(Country)
class CountryAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'phone_code']
    search_fields = ['name', 'code']
    ordering = ['name']


@admin.register(Currency)
class CurrencyAdmin(admin.ModelAdmin):
    list_display = ['name', 'code', 'symbol', 'is_active']
    list_filter = ['is_active']
    search_fields = ['name', 'code']
    ordering = ['name']


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ['user', 'company', 'activity_type', 'timestamp']
    list_filter = ['activity_type', 'timestamp', 'company']
    search_fields = ['user__email', 'description']
    readonly_fields = ['timestamp', 'user', 'company', 'activity_type', 'description']
    ordering = ['-timestamp']
    
    def has_add_permission(self, request):
        return False  # Don't allow manual creation of activity logs
    
    def has_change_permission(self, request, obj=None):
        return False  # Read-only
    
    def has_delete_permission(self, request, obj=None):
        return False  # Don't allow deletion