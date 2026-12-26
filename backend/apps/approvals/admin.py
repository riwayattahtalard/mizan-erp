from django.contrib import admin

from apps.approvals.models import (
    ApprovalDecision, ApprovalPolicy, ApprovalRequest, ApprovalStep,
)


class ApprovalStepInline(admin.TabularInline):
    model = ApprovalStep
    extra = 1


@admin.register(ApprovalPolicy)
class ApprovalPolicyAdmin(admin.ModelAdmin):
    list_display = ['name', 'company', 'document_type', 'min_amount', 'max_amount',
                    'priority', 'is_active']
    list_filter = ['document_type', 'is_active', 'company']
    search_fields = ['name']
    inlines = [ApprovalStepInline]


class ApprovalDecisionInline(admin.TabularInline):
    model = ApprovalDecision
    extra = 0
    readonly_fields = ['step_order', 'approver', 'decision', 'comment', 'decided_at']
    can_delete = False


@admin.register(ApprovalRequest)
class ApprovalRequestAdmin(admin.ModelAdmin):
    list_display = ['label', 'company', 'document_type', 'amount', 'state',
                    'current_order', 'requested_by', 'created_at']
    list_filter = ['state', 'document_type', 'company']
    search_fields = ['label']
    readonly_fields = ['content_type', 'object_id', 'document_type', 'amount', 'label']
    inlines = [ApprovalDecisionInline]
