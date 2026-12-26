from rest_framework import serializers
from apps.core.validators import BoundsValidationMixin
from .models import Unit, Category, Article
# Le plan comptable des catégories est celui de la comptabilité : un seul
# référentiel, celui qui produit réellement le bilan.
from apps.accounting.serializers import LedgerAccountSerializer
from apps.customfields.serializers import CustomDataSerializerMixin


class UnitSerializer(serializers.ModelSerializer):
    class Meta:
        model = Unit
        fields = ['id', 'name', 'category', 'type', 'company', 'created_at', 'updated_at']
        read_only_fields = ['id', 'company', 'created_at', 'updated_at']


class CategorySerializer(serializers.ModelSerializer):
    parent_category_name = serializers.CharField(source='parent_category.name', read_only=True)
    full_path = serializers.CharField(source='get_full_path', read_only=True)
    force_removal_strategy_display = serializers.CharField(source='get_force_removal_strategy_display', read_only=True)
    costing_method_display = serializers.CharField(source='get_costing_method_display', read_only=True)
    inventory_valuation_display = serializers.CharField(source='get_inventory_valuation_display', read_only=True)
    
    # Nested accounting account details
    income_account_details = LedgerAccountSerializer(source='income_account', read_only=True)
    expense_account_details = LedgerAccountSerializer(source='expense_account', read_only=True)
    stock_input_account_details = LedgerAccountSerializer(source='stock_input_account', read_only=True)
    stock_output_account_details = LedgerAccountSerializer(source='stock_output_account', read_only=True)
    stock_valuation_account_details = LedgerAccountSerializer(source='stock_valuation_account', read_only=True)
    
    class Meta:
        model = Category
        fields = [
            'id', 'name', 'parent_category', 'parent_category_name', 'full_path',
            'force_removal_strategy', 'force_removal_strategy_display',
            'costing_method', 'costing_method_display',
            'inventory_valuation', 'inventory_valuation_display',
            'income_account', 'income_account_details',
            'expense_account', 'expense_account_details',
            'stock_input_account', 'stock_input_account_details',
            'stock_output_account', 'stock_output_account_details',
            'stock_valuation_account', 'stock_valuation_account_details',
            'company', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'company', 'created_at', 'updated_at']


class ArticleSerializer(BoundsValidationMixin, CustomDataSerializerMixin, serializers.ModelSerializer):
    non_negative_fields = ('tax_rate', 'min_stock_level', 'duration_minutes')
    article_type_display = serializers.CharField(source='get_article_type_display', read_only=True)
    category_name = serializers.CharField(source='category.name', read_only=True)
    category_path = serializers.CharField(source='category.get_full_path', read_only=True)
    unit_of_measure_name = serializers.CharField(source='unit_of_measure.name', read_only=True)
    purchase_unit_of_measure_name = serializers.CharField(source='purchase_unit_of_measure.name', read_only=True)
    
    # Calculated fields
    profit_margin = serializers.ReadOnlyField()
    profit_amount = serializers.ReadOnlyField()

    # Prix HT / TVA / TTC, calculés selon que sale_price est saisi HT ou TTC.
    net_price = serializers.SerializerMethodField()
    tax_amount = serializers.SerializerMethodField()
    gross_price = serializers.SerializerMethodField()
    pricing_model_display = serializers.CharField(source='get_pricing_model_display', read_only=True)
    
    # Nested details
    category_details = CategorySerializer(source='category', read_only=True)
    unit_of_measure_details = UnitSerializer(source='unit_of_measure', read_only=True)
    purchase_unit_of_measure_details = UnitSerializer(source='purchase_unit_of_measure', read_only=True)
    
    class Meta:
        model = Article
        fields = [
            'custom_data',
            'id', 'name', 'article_type', 'article_type_display',
            'category', 'category_name', 'category_path', 'category_details',
            'code', 'description',
            'can_be_sold', 'can_be_purchased',
            'sale_price', 'cost', 'profit_margin', 'profit_amount',
            # Champs venus du catalogue « produits » lors de sa fusion ici.
            'pricing_model', 'pricing_model_display', 'duration_minutes',
            'tax_rate', 'tax_inclusive', 'net_price', 'tax_amount', 'gross_price',
            'is_billable', 'requires_approval', 'is_active',
            'min_stock_level',
            'barcode',
            'unit_of_measure', 'unit_of_measure_name', 'unit_of_measure_details',
            'purchase_unit_of_measure', 'purchase_unit_of_measure_name', 'purchase_unit_of_measure_details',
            'company', 'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'company', 'created_at', 'updated_at',
            'profit_margin', 'profit_amount',
            'net_price', 'tax_amount', 'gross_price', 'pricing_model_display',
        ]
        # DRF ≥ 3.15 déduit un validateur de la contrainte (company, code) et
        # rend alors « code » obligatoire — or la contrainte est conditionnelle
        # (unique seulement s'il est renseigné) et la société est en lecture
        # seule. L'unicité reste garantie par la base.
        validators = []

    def get_net_price(self, obj):
        return float(obj.get_net_price())

    def get_tax_amount(self, obj):
        return float(obj.get_tax_amount())

    def get_gross_price(self, obj):
        return float(obj.get_gross_price())


class ArticleListSerializer(serializers.ModelSerializer):
    """Simplified serializer for list views"""
    article_type_display = serializers.CharField(source='get_article_type_display', read_only=True)
    category_name = serializers.CharField(source='category.name', read_only=True)
    unit_of_measure_name = serializers.CharField(source='unit_of_measure.name', read_only=True)
    profit_margin = serializers.ReadOnlyField()
    
    class Meta:
        model = Article
        fields = [
            'id', 'name', 'article_type', 'article_type_display',
            'category_name', 'can_be_sold', 'can_be_purchased',
            'sale_price', 'cost', 'profit_margin', 'barcode',
            'unit_of_measure_name', 'created_at'
        ]


class CategoryListSerializer(serializers.ModelSerializer):
    """Simplified serializer for list views"""
    parent_category_name = serializers.CharField(source='parent_category.name', read_only=True)
    full_path = serializers.CharField(source='get_full_path', read_only=True)
    articles_count = serializers.IntegerField(source='articles.count', read_only=True)
    
    class Meta:
        model = Category
        fields = [
            'id', 'name', 'parent_category_name', 'full_path',
            'force_removal_strategy', 'costing_method', 'articles_count',
            'created_at'
        ]