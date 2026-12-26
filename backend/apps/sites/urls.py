# backend/apps/sites/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import SiteViewSet, SiteCategoryViewSet

router = DefaultRouter()
# Specific prefixes must be registered before the catch-all '' (SiteViewSet),
# otherwise '/sites/categories/' would be matched as a site detail (pk='categories').
router.register(r'categories', SiteCategoryViewSet, basename='site-category')
router.register(r'', SiteViewSet, basename='site')

urlpatterns = [
    path('', include(router.urls)),
]