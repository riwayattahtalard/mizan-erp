from django.contrib import admin

from .models import Opportunity, OpportunityTask


@admin.register(Opportunity)
class OpportunityAdmin(admin.ModelAdmin):
    list_display = ['title', 'contact', 'stage', 'amount', 'probability', 'expected_close', 'company']
    list_filter = ['stage', 'company']
    search_fields = ['title', 'contact__name']


@admin.register(OpportunityTask)
class OpportunityTaskAdmin(admin.ModelAdmin):
    list_display = ['title', 'due_date', 'done', 'contact', 'opportunity', 'company']
    list_filter = ['done', 'company']
    search_fields = ['title']
