from django.contrib import admin

from apps.pricing.models import PriceList, PriceRule


class PriceRuleInline(admin.TabularInline):
    model = PriceRule
    extra = 1


@admin.register(PriceList)
class PriceListAdmin(admin.ModelAdmin):
    list_display = ['name', 'company', 'priority', 'valid_from', 'valid_to', 'is_active']
    list_filter = ['is_active', 'company']
    search_fields = ['name']
    filter_horizontal = ['categories', 'contacts']
    inlines = [PriceRuleInline]
