from django.contrib import admin
from .models import Notification, NotificationSettings, NotificationTemplate


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ['title', 'recipient', 'notification_type', 'priority', 'is_read', 'created_at']
    list_filter = ['notification_type', 'priority', 'is_read', 'company', 'created_at']
    search_fields = ['title', 'message', 'recipient__email', 'recipient__first_name', 'recipient__last_name']
    readonly_fields = ['created_at', 'updated_at', 'read_at', 'email_sent_at', 'push_sent_at']
    date_hierarchy = 'created_at'
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('title', 'message', 'notification_type', 'priority')
        }),
        ('Recipients', {
            'fields': ('recipient', 'company')
        }),
        ('Status', {
            'fields': ('is_read', 'read_at')
        }),
        ('Delivery Status', {
            'fields': ('email_sent', 'email_sent_at', 'push_sent', 'push_sent_at'),
            'classes': ('collapse',)
        }),
        ('Related Object', {
            'fields': ('content_type', 'object_id'),
            'classes': ('collapse',)
        }),
        ('Metadata', {
            'fields': ('data', 'action_url', 'expires_at', 'created_by'),
            'classes': ('collapse',)
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at'),
            'classes': ('collapse',)
        }),
    )


@admin.register(NotificationSettings)
class NotificationSettingsAdmin(admin.ModelAdmin):
    list_display = ['user', 'company', 'enabled']
    list_filter = ['enabled', 'company']
    search_fields = ['user__email', 'user__first_name', 'user__last_name', 'company__name']
    
    fieldsets = (
        ('Basic Settings', {
            'fields': ('user', 'company', 'enabled')
        }),
        ('Notification Types', {
            'fields': ('contact_notifications', 'site_notifications', 'contract_notifications', 
                      'invoice_notifications', 'user_notifications', 'system_notifications')
        }),
        ('Quiet Hours', {
            'fields': ('quiet_hours_enabled', 'quiet_hours_start', 'quiet_hours_end', 'weekend_notifications'),
            'classes': ('collapse',)
        })
    )


@admin.register(NotificationTemplate)
class NotificationTemplateAdmin(admin.ModelAdmin):
    list_display = ['notification_type', 'is_active', 'created_at']
    list_filter = ['notification_type', 'is_active']
    search_fields = ['notification_type', 'title_template']
    
    fieldsets = (
        ('Basic Information', {
            'fields': ('notification_type', 'is_active')
        }),
        ('Templates', {
            'fields': ('title_template', 'email_subject_template', 'email_body_template')
        }),
        ('Push Templates', {
            'fields': ('push_title_template', 'push_body_template')
        }),
        ('Documentation', {
            'fields': ('available_variables',),
            'classes': ('collapse',)
        })
    )