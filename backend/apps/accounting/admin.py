# backend/apps/accounting/admin.py
from django.contrib import admin

from apps.accounting.models import LedgerAccount, JournalEntry, JournalEntryLine


@admin.register(LedgerAccount)
class LedgerAccountAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'account_class', 'statement', 'company', 'is_active')
    list_filter = ('account_class', 'statement', 'is_active', 'company')
    search_fields = ('code', 'name')
    ordering = ('company', 'code')


class JournalEntryLineInline(admin.TabularInline):
    model = JournalEntryLine
    extra = 0


@admin.register(JournalEntry)
class JournalEntryAdmin(admin.ModelAdmin):
    list_display = ('entry_number', 'journal', 'date', 'reference', 'label', 'company', 'is_posted')
    list_filter = ('journal', 'is_posted', 'company')
    search_fields = ('entry_number', 'reference', 'label')
    date_hierarchy = 'date'
    inlines = [JournalEntryLineInline]
