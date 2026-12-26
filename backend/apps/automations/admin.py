from django.contrib import admin

from apps.automations.models import AutomationAction, AutomationRule, AutomationRun


class AutomationActionInline(admin.TabularInline):
    model = AutomationAction
    extra = 1


@admin.register(AutomationRule)
class AutomationRuleAdmin(admin.ModelAdmin):
    list_display = ['name', 'company', 'target', 'trigger', 'is_active', 'run_once']
    list_filter = ['target', 'trigger', 'is_active', 'company']
    search_fields = ['name']
    inlines = [AutomationActionInline]


@admin.register(AutomationRun)
class AutomationRunAdmin(admin.ModelAdmin):
    list_display = ['rule', 'object_label', 'status', 'ran_at']
    list_filter = ['status', 'company']
    readonly_fields = ['rule', 'company', 'object_id', 'object_label',
                       'status', 'detail', 'ran_at']
