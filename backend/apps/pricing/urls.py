from rest_framework.routers import DefaultRouter

from apps.pricing.views import PriceListViewSet, PriceResolutionViewSet

router = DefaultRouter()
router.register('price-lists', PriceListViewSet, basename='price-list')
router.register('resolve', PriceResolutionViewSet, basename='price-resolve')

urlpatterns = router.urls
