from rest_framework import viewsets, filters, status
from rest_framework.decorators import action
from rest_framework.response import Response
from django_filters.rest_framework import DjangoFilterBackend
from apps.core.mixins import CompanyFilterMixin
from apps.core.permissions import BASE_PERMISSIONS, HasCompanyAccess, HasModuleAccess, SharedReadMixin
from apps.core.utils import ActivityLogger
from .models import Unit, Category, Article
from .serializers import (
    UnitSerializer, CategorySerializer, 
    ArticleSerializer, ArticleListSerializer, CategoryListSerializer
)


class UnitViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """
    ViewSet for managing units of measure
    """
    queryset = Unit.objects.all()
    serializer_class = UnitSerializer
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['category', 'type']
    search_fields = ['name', 'category', 'type']
    ordering_fields = ['name', 'category', 'created_at']
    ordering = ['name']


class CategoryViewSet(CompanyFilterMixin, viewsets.ModelViewSet):
    """
    ViewSet for managing article categories
    """
    queryset = Category.objects.all()
    permission_classes = BASE_PERMISSIONS
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['parent_category', 'force_removal_strategy', 'costing_method', 'inventory_valuation']
    search_fields = ['name']
    ordering_fields = ['name', 'created_at']
    ordering = ['name']

    def get_serializer_class(self):
        if self.action == 'list':
            return CategoryListSerializer
        return CategorySerializer

    @action(detail=False, methods=['get'])
    def tree(self, request):
        """
        Get categories in a tree structure
        """
        # Get all root categories (no parent)
        root_categories = self.get_queryset().filter(parent_category=None)
        
        def build_tree(category):
            serializer = CategoryListSerializer(category, context={'request': request})
            data = serializer.data
            
            # Get subcategories
            subcategories = category.subcategories.all()
            if subcategories:
                data['subcategories'] = [build_tree(sub) for sub in subcategories]
            
            return data
        
        tree_data = [build_tree(cat) for cat in root_categories]
        return Response(tree_data)


class ArticleViewSet(SharedReadMixin, CompanyFilterMixin, viewsets.ModelViewSet):
    """
    ViewSet for managing articles
    """
    queryset = Article.objects.select_related('category', 'unit_of_measure', 'purchase_unit_of_measure')
    permission_classes = BASE_PERMISSIONS
    owner_modules = {'articles'}
    # Le catalogue se choisit partout où l'on vend, achète, stocke ou
    # consomme : lignes de facture et de commande, produits utilisés lors
    # d'un passage (web et application agent), mouvements de stock,
    # conventions d'une fiche client, lignes d'un contrat.
    reader_modules = {
        'billing', 'purchasing', 'stock', 'planning', 'passages', 'scan',
        'contacts', 'companies',
    }
    filter_backends = [DjangoFilterBackend, filters.SearchFilter, filters.OrderingFilter]
    filterset_fields = ['article_type', 'category', 'can_be_sold', 'can_be_purchased']
    search_fields = ['name', 'barcode']
    ordering_fields = ['name', 'sale_price', 'cost', 'created_at']
    ordering = ['name']

    def get_serializer_class(self):
        if self.action == 'list':
            return ArticleListSerializer
        return ArticleSerializer

    def perform_create(self, serializer):
        super().perform_create(serializer)
        article = serializer.instance
        ActivityLogger.log_article_created(
            user=self.request.user, company=article.company, article=article, request=self.request,
        )

    def perform_update(self, serializer):
        super().perform_update(serializer)
        article = serializer.instance
        ActivityLogger.log_article_updated(
            user=self.request.user, company=article.company, article=article, request=self.request,
        )

    def perform_destroy(self, instance):
        company = instance.company
        name = instance.name
        super().perform_destroy(instance)
        ActivityLogger.log_article_deleted(
            user=self.request.user, company=company, name=name, request=self.request,
        )

    @action(detail=False, methods=['get'])
    def stats(self, request):
        """
        Get articles statistics
        """
        queryset = self.get_queryset()
        
        stats = {
            'total_articles': queryset.count(),
            'by_type': {},
            'can_be_sold': queryset.filter(can_be_sold=True).count(),
            'can_be_purchased': queryset.filter(can_be_purchased=True).count(),
            'with_barcode': queryset.exclude(barcode='').count(),
        }
        
        # Count by article type
        for type_code, type_name in Article.ARTICLE_TYPES:
            count = queryset.filter(article_type=type_code).count()
            stats['by_type'][type_code] = {
                'name': type_name,
                'count': count
            }
        
        return Response(stats)

    @action(detail=False, methods=['get'])
    def sellable(self, request):
        """
        Get articles that can be sold
        """
        sellable_articles = self.get_queryset().filter(can_be_sold=True)
        page = self.paginate_queryset(sellable_articles)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        
        serializer = self.get_serializer(sellable_articles, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=['get'])
    def purchasable(self, request):
        """
        Get articles that can be purchased
        """
        purchasable_articles = self.get_queryset().filter(can_be_purchased=True)
        page = self.paginate_queryset(purchasable_articles)
        if page is not None:
            serializer = self.get_serializer(page, many=True)
            return self.get_paginated_response(serializer.data)
        
        serializer = self.get_serializer(purchasable_articles, many=True)
        return Response(serializer.data)

    @action(detail=True, methods=['post'])
    def duplicate(self, request, pk=None):
        """
        Duplicate an article
        """
        article = self.get_object()
        
        # Create a copy with a new name
        new_article = Article.objects.create(
            name=f"{article.name} (Copie)",
            article_type=article.article_type,
            category=article.category,
            can_be_sold=article.can_be_sold,
            can_be_purchased=article.can_be_purchased,
            sale_price=article.sale_price,
            cost=article.cost,
            barcode='',  # Clear barcode for the copy
            unit_of_measure=article.unit_of_measure,
            purchase_unit_of_measure=article.purchase_unit_of_measure,
            company=article.company
        )
        
        serializer = self.get_serializer(new_article)
        return Response(serializer.data, status=status.HTTP_201_CREATED)
