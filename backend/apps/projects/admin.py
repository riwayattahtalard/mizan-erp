# backend/apps/projects/admin.py
from django.contrib import admin

from .models import Expense, ExpenseCategory, LabourRate, Project, ProjectTask, TimeEntry


class ProjectTaskInline(admin.TabularInline):
    model = ProjectTask
    extra = 0
    fields = ['name', 'kind', 'status', 'assignee', 'due_date', 'estimated_hours', 'is_billable']


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ['code', 'name', 'client', 'billing_mode', 'status', 'end_date', 'margin']
    list_filter = ['company', 'status', 'billing_mode']
    search_fields = ['code', 'name', 'client__name']
    autocomplete_fields = ['client', 'site', 'manager']
    inlines = [ProjectTaskInline]

    @admin.display(description="Marge")
    def margin(self, obj):
        from .services import project_financials
        financials = project_financials(obj)
        pct = financials['margin_pct']
        return f"{financials['margin']} DT" + (f" ({pct} %)" if pct is not None else "")


@admin.register(ProjectTask)
class ProjectTaskAdmin(admin.ModelAdmin):
    list_display = ['name', 'project', 'status', 'assignee', 'due_date', 'is_billable']
    list_filter = ['company', 'status', 'kind']
    search_fields = ['name', 'project__name']


@admin.register(TimeEntry)
class TimeEntryAdmin(admin.ModelAdmin):
    list_display = ['date', 'user', 'project', 'hours', 'is_billable', 'source', 'invoice']
    list_filter = ['company', 'source', 'is_billable', 'date']
    search_fields = ['project__name', 'user__username', 'note']
    readonly_fields = ['cost_rate', 'billing_rate', 'appointment']


@admin.register(ExpenseCategory)
class ExpenseCategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'company', 'code', 'is_billable_default', 'requires_receipt',
                    'mileage_rate', 'monthly_cap', 'is_active']
    list_filter = ['company', 'is_active']
    search_fields = ['name', 'code']


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ['date', 'user', 'category', 'amount_ttc', 'status', 'project', 'is_billable']
    list_filter = ['company', 'status', 'category', 'payment_method', 'date']
    search_fields = ['description', 'merchant', 'user__username']
    readonly_fields = ['submitted_at', 'reviewed_by', 'reviewed_at', 'ocr_data',
                       'ai_suggested_category', 'ai_confidence']
    autocomplete_fields = ['project']


@admin.register(LabourRate)
class LabourRateAdmin(admin.ModelAdmin):
    list_display = ['company', 'user', 'effective_from', 'hourly_cost', 'hourly_price', 'label']
    list_filter = ['company']
    search_fields = ['user__username', 'label']
