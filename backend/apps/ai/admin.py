# backend/apps/ai/admin.py
from django.contrib import admin

from .models import AIBriefing, PendingAction


@admin.register(PendingAction)
class PendingActionAdmin(admin.ModelAdmin):
    """Journal des actions proposées par l'assistant.

    En lecture seule : cette table est une trace d'audit — qui a demandé quoi,
    qui a validé, ce qui en est sorti. La modifier depuis l'admin détruirait sa
    seule raison d'être.
    """

    list_display = ['created_at', 'company', 'user', 'tool', 'status', 'resolved_at']
    list_filter = ['company', 'status', 'tool', 'created_at']
    search_fields = ['summary', 'user__username', 'tool']
    readonly_fields = [
        'company', 'user', 'tool', 'payload', 'summary', 'status',
        'expires_at', 'resolved_at', 'result', 'error', 'created_at', 'updated_at',
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(AIBriefing)
class AIBriefingAdmin(admin.ModelAdmin):
    """Briefings du matin. Utile pour relire ce que le modèle a écrit, et
    surtout pour surveiller ``neutralized_amounts`` : une colonne qui se
    remplit signale un modèle qui recommence à inventer des montants."""

    list_display = ['for_date', 'company', 'model', 'created_at']
    list_filter = ['company', 'for_date']
    search_fields = ['content', 'company__name']
    readonly_fields = [
        'company', 'for_date', 'content', 'data', 'tools', 'model',
        'neutralized_amounts', 'created_at', 'updated_at',
    ]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
