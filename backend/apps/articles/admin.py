from django.contrib import admin
from .models import Unit, Category, Article


@admin.register(Unit)
class UnitAdmin(admin.ModelAdmin):
    list_display = ['name', 'category', 'type', 'company', 'created_at']
    list_filter = ['category', 'type', 'company', 'created_at']
    search_fields = ['name', 'category', 'type']
    ordering = ['name']


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'parent_category', 'force_removal_strategy', 'costing_method', 'company']
    list_filter = ['force_removal_strategy', 'costing_method', 'inventory_valuation', 'company', 'created_at']
    search_fields = ['name']
    ordering = ['name']
    readonly_fields = ['created_at', 'updated_at']
    
    fieldsets = (
        ('Informations de base', {
            'fields': ('name', 'parent_category', 'company')
        }),
        ('Stratégies de gestion', {
            'fields': ('force_removal_strategy', 'costing_method', 'inventory_valuation')
        }),
        ('Comptes comptables', {
            'fields': ('income_account', 'expense_account', 'stock_input_account', 'stock_output_account', 'stock_valuation_account'),
            'classes': ['collapse']
        }),
        ('Métadonnées', {
            'fields': ('created_at', 'updated_at'),
            'classes': ['collapse']
        })
    )


@admin.register(Article)
class ArticleAdmin(admin.ModelAdmin):
    list_display = ['name', 'article_type', 'category', 'can_be_sold', 'can_be_purchased', 'sale_price', 'cost', 'company']
    list_filter = ['article_type', 'can_be_sold', 'can_be_purchased', 'category', 'company', 'created_at']
    search_fields = ['name', 'barcode']
    ordering = ['name']
    readonly_fields = ['created_at', 'updated_at', 'profit_margin', 'profit_amount']
    
    fieldsets = (
        ('Informations de base', {
            'fields': ('name', 'article_type', 'category', 'barcode', 'company')
        }),
        ('Options de vente et achat', {
            'fields': ('can_be_sold', 'can_be_purchased')
        }),
        ('Prix et coûts', {
            'fields': ('sale_price', 'cost', 'profit_amount', 'profit_margin')
        }),
        ('Unités de mesure', {
            'fields': ('unit_of_measure', 'purchase_unit_of_measure')
        }),
        ('Métadonnées', {
            'fields': ('created_at', 'updated_at'),
            'classes': ['collapse']
        })
    )
    
    def profit_amount(self, obj):
        return f"{obj.profit_amount:.2f}"
    profit_amount.short_description = "Marge bénéficiaire (montant)"
    
    def profit_margin(self, obj):
        return f"{obj.profit_margin:.2f}%"
    profit_margin.short_description = "Marge bénéficiaire (%)"
