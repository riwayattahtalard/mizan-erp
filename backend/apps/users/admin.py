# backend/apps/users/admin.py
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import User, UserCompanyRole, UserInvitation


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ['email', 'first_name', 'last_name', 'default_company', 'is_active', 'date_joined']
    list_filter = ['is_active', 'date_joined', 'default_company']
    search_fields = ['email', 'first_name', 'last_name']
    ordering = ['-date_joined']
    
    fieldsets = BaseUserAdmin.fieldsets + (
        ('Company Information', {
            'fields': ('default_company',)
        }),
        ('Personal Information', {
            'fields': ('phone', 'avatar', 'language', 'timezone', 'theme')
        }),
        ('Login Information', {
            'fields': ('last_login_company',)
        }),
    )
    
    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ('Personal Information', {
            'fields': ('first_name', 'last_name', 'phone', 'default_company')
        }),
    )
    
    filter_horizontal = ['groups', 'user_permissions']


@admin.register(UserCompanyRole)
class UserCompanyRoleAdmin(admin.ModelAdmin):
    list_display = ['user', 'company', 'role', 'is_active', 'invited_at']
    list_filter = ['role', 'is_active', 'company']
    search_fields = ['user__email', 'user__first_name', 'user__last_name', 'company__name']
    readonly_fields = ['invited_at']
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('user', 'company', 'role', 'is_active')
        }),
        ('Permissions', {
            'fields': (
                'can_create_contacts', 'can_edit_contacts', 'can_delete_contacts',
                'can_manage_users', 'can_view_financials', 'can_export_data',
                'can_manage_sites', 'can_manage_contracts', 'can_manage_company_settings'
            )
        }),
        ('Assignment Settings', {
            'fields': ('can_see_all_contacts', 'can_assign_contacts')
        }),
        ('Metadata', {
            'fields': ('invited_at', 'activated_at', 'created_by')
        }),
    )


@admin.register(UserInvitation)
class UserInvitationAdmin(admin.ModelAdmin):
    list_display = ['email', 'company', 'role', 'status', 'invited_at', 'expires_at']
    list_filter = ['status', 'role', 'company']
    search_fields = ['email', 'company__name']
    readonly_fields = ['token', 'invited_at', 'accepted_at']
    ordering = ['-invited_at']
