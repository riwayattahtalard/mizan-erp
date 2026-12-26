from rest_framework.routers import DefaultRouter

from apps.helpdesk.views import SlaPolicyViewSet, TicketViewSet

router = DefaultRouter()
router.register('sla', SlaPolicyViewSet, basename='sla-policy')
router.register('tickets', TicketViewSet, basename='ticket')

urlpatterns = router.urls
