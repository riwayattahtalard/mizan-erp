from django.contrib import admin

from apps.customfields.models import CustomFieldDefinition


@admin.register(CustomFieldDefinition)
class CustomFieldDefinitionAdmin(admin.ModelAdmin):
    list_display = ['label', 'company', 'target', 'key', 'field_type',
                    'is_required', 'is_active', 'position']
    list_filter = ['target', 'field_type', 'is_active', 'company']
    search_fields = ['label', 'key']
