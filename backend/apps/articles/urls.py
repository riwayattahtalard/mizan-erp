from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import UnitViewSet, CategoryViewSet, ArticleViewSet

# Create router and register viewsets
router = DefaultRouter()
router.register(r'units', UnitViewSet, basename='unit')
router.register(r'categories', CategoryViewSet, basename='category')
router.register(r'articles', ArticleViewSet, basename='article')

urlpatterns = [
    path('', include(router.urls)),
]