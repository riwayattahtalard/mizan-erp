# backend/apps/contracts/urls.py
from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import ContractViewSet

router = DefaultRouter()
# Le catch-all ``r''`` capture ``/contracts/<n'importe quoi>/`` comme un
# détail de contrat : tout préfixe explicite doit être enregistré AVANT lui,
# sinon il devient injoignable.
router.register(r'', ContractViewSet, basename='contract')

urlpatterns = [
    path('', include(router.urls)),
]
